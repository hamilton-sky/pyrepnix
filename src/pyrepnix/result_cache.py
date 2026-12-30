"""Conservative, opt-in local result reuse for deterministic built-in checks."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import platform
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pyrepnix import __version__
from pyrepnix.config.settings import Config
from pyrepnix.core.models import SEVERITY_ORDER, Finding, HealthResult
from pyrepnix.planning import Task
from pyrepnix.providers.api_compatibility import API_ID, _sources
from pyrepnix.providers.catalog import PROVIDERS_BY_ID
from pyrepnix.providers.performance import PERFORMANCE_ID
from pyrepnix.providers.regression_data import RegressionError, inside
from pyrepnix.providers.targets import ruff_targets
from pyrepnix.repository.detect import MAX_FILES, RepositoryContext, _is_test_file, _walk
from pyrepnix.repository.scopes import scope_of
from pyrepnix.repository.toml import load_toml
from pyrepnix.runners.command import run_command

CACHE_VERSION = 3
MAX_INPUT_BYTES = 128 * 1024 * 1024
MAX_ENTRY_BYTES = 8 * 1024 * 1024
ELIGIBLE = frozenset({"ruff", "ruff-format"})
QUALITY = frozenset({"complexity", "duplicate-blocks", "import-cycles"})
STATIC = frozenset({API_ID, PERFORMANCE_ID}) | QUALITY
# These are Ruff's default excluded directories. If the configuration replaces its
# default excludes or a target explicitly enters one of them, reuse is disabled.
IGNORED = frozenset({".git", ".venv", ".ruff_cache", ".mypy_cache", ".pytest_cache"})
NATIVE_MAGIC = {
    b"\x7fELF",
    b"\xfe\xed\xfa\xce",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"\xbe\xba\xfe\xca",
}


def _encoded(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _sha(value: Any) -> str:
    return hashlib.sha256(_encoded(value)).hexdigest()


def _cache_directory(root: Path) -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache").expanduser().resolve()
    directory = (base / "pyrepnix" / "checks-v1").resolve()
    if directory == root or root in directory.parents:
        raise ValueError("cache must live outside the checked repository")
    return directory


def eligible(task: Task, config: Config | None = None) -> bool:
    if not (
        task.provider is not None
        and task.provider is PROVIDERS_BY_ID.get(task.id)
        and not task.skip
        and not task.unavailable
        and task.tests is None
    ):
        return False
    if task.id in STATIC:
        return config is not None and task.command == [] and (task.id != PERFORMANCE_ID or not config.performance_run)
    if task.id not in ELIGIBLE or not task.command or len(task.command) != 1 or not Path(task.command[0]).is_absolute():
        return False
    try:
        assert task.command
        with Path(task.command[0]).open("rb") as stream:
            magic = stream.read(4)
        return magic in NATIVE_MAGIC or magic.startswith(b"MZ")
    except OSError:
        return False


class _Snapshot:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str]] = []
        self.bytes = 0

    def file(self, path: Path, label: str) -> None:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("cannot fingerprint a symlink or special input")
        if self.bytes + info.st_size > MAX_INPUT_BYTES or len(self.entries) >= MAX_FILES:
            raise ValueError("input exceeds cache fingerprint limit")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(128 * 1024), b""):
                self.bytes += len(block)
                if self.bytes > MAX_INPUT_BYTES:
                    raise ValueError("input exceeds cache fingerprint limit")
                digest.update(block)
        after = path.lstat()
        if (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode) != (
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
            after.st_mode,
        ):
            raise ValueError("file changed during fingerprint")
        self.entries.append((label, f"{info.st_mode:o}:{digest.hexdigest()}"))

    def optional(self, path: Path) -> None:
        # Broken symlinks are unsafe as well.
        if path.exists() or path.is_symlink():
            self.file(path, str(path))
        else:
            self.entries.append((str(path), "absent"))


def _check_configuration(path: Path) -> None:
    data = load_toml(path)
    if path.name == "pyproject.toml":
        data = data.get("tool", {}).get("ruff", {})
    # Extends may load config outside the repository. Arbitrary exclude overrides
    # could include cache and virtual environment trees that we omit.
    if not isinstance(data, dict) or {"extend", "exclude", "cache-dir"} & data.keys():
        raise ValueError("Ruff configuration references inputs outside the supported snapshot")
    for source in (*data.get("src", ()), *data.get("namespace-packages", ())):
        if (
            not isinstance(source, str)
            or Path(source).is_absolute()
            or bool(set(Path(source).parts) & (IGNORED | {".."}))
            or any(character in source for character in "~$*?[]{}%")
        ):
            raise ValueError("external Ruff source paths")


def _git_configs(snapshot: _Snapshot, paths: list[Path], root: Path) -> None:
    """Inspect every possible Git config include without assuming Git and Ruff choose the same one."""
    seen: set[Path] = set()
    while paths:
        path = paths.pop().absolute()
        if path in seen:
            continue
        seen.add(path)
        if len(seen) > 100:
            raise ValueError("too many Git config includes")
        snapshot.optional(path)
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8").lower()
        if "excludesfile" in text:
            raise ValueError("Ruff may use external Git ignore configuration")
        if "include" not in text:
            continue
        binary = shutil.which("git")
        if not binary:
            raise ValueError("cannot resolve external Git configuration")
        result = run_command(
            [
                binary,
                "config",
                "--file",
                str(path),
                "--no-includes",
                "--path",
                "--null",
                "--get-regexp",
                r"^include.*\.path$",
            ],
            root,
            5,
        )
        if result.exit_code == 0 and result.stdout.endswith("\0"):
            for item in result.stdout[:-1].split("\0"):
                _, include = item.split("\n", 1)
                paths.append(path.parent / include)
        elif result.exit_code != 1:
            raise ValueError("cannot resolve external Git configuration")


def _external_inputs(snapshot: _Snapshot, root: Path) -> None:
    if any(name in os.environ for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS")):
        raise ValueError("nonstandard Git settings")
    home = Path.home()
    config_dir = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    external_configs = [*root.parents, config_dir / "ruff", home / ".ruff", home / "Library/Application Support/ruff"]
    if appdata := os.environ.get("APPDATA"):
        external_configs.append(Path(appdata) / "ruff")
    for directory in external_configs:
        for filename in ("ruff.toml", ".ruff.toml", "pyproject.toml"):
            path = directory / filename
            if path.exists() or path.is_symlink():
                raise ValueError("potential external Ruff configuration")
    for directory in root.parents:
        if (directory / ".git").exists():
            raise ValueError("repository is nested inside a Git working tree")
        snapshot.optional(directory / ".gitignore")
        snapshot.optional(directory / ".ignore")
    git = root / ".git"
    if git.is_symlink() or (git.exists() and not git.is_dir()):
        raise ValueError("Git metadata outside the repository")
    git_files = [home / ".gitconfig", config_dir / "git/config", Path("/etc/gitconfig"), git / "config"]
    git_files.extend(
        Path(os.environ[name]) for name in ("GIT_CONFIG_SYSTEM", "GIT_CONFIG_GLOBAL") if name in os.environ
    )
    count = int(os.environ.get("GIT_CONFIG_COUNT", "0"))
    if not 0 <= count <= 1000:
        raise ValueError("nonstandard Git settings")
    git_keys = [os.environ.get(f"GIT_CONFIG_KEY_{index}", "").lower() for index in range(count)]
    if any(key == "core.excludesfile" or key.startswith("include") for key in git_keys):
        raise ValueError("external Git configuration from environment")
    _git_configs(snapshot, git_files, root)
    for path in (config_dir / "git/ignore", git / "info/exclude", git / "index", git / "HEAD"):
        snapshot.optional(path)


def _static_path(root: Path, relative: str) -> Path:
    path = inside(root, relative)
    for component in (path, *path.parents):
        if component == root:
            break
        if component.is_symlink():
            raise ValueError("symlinked static input")
    return path


def _static_file(snapshot: _Snapshot, root: Path, relative: str) -> Path:
    path = _static_path(root, relative)
    snapshot.file(path, relative)
    return path


def _quality_inputs(task: Task, ctx: RepositoryContext, config: Config, snapshot: _Snapshot) -> dict[str, Any]:
    selected = {Path(file).as_posix() for file in task.paths} if task.paths is not None else None

    def included(file: str) -> bool:
        return (
            file.endswith(".py")
            and (task.scope is None or scope_of(file, ctx.scopes) == task.scope)
            and (selected is None or file in selected)
        )

    sources = sorted(file for file in ctx.source_files if included(file))
    # Recheck discovery against the planned context before both lookup and write.
    # A new/deleted source during the run must never publish a partial snapshot.
    current = _walk(ctx.root)
    if len(current) >= MAX_FILES or sources != sorted(
        file for file in current if included(file) and not _is_test_file(file)
    ):
        raise ValueError("quality source membership changed or exceeded discovery limit")
    for file in sources:
        _static_file(snapshot, ctx.root, file)
    if task.id == "complexity":
        return {"maximum": config.max_complexity}
    if task.id == "duplicate-blocks":
        return {"minimum": config.min_duplicate_lines}
    return {}


def _static_inputs(task: Task, ctx: RepositoryContext, config: Config) -> dict[str, Any]:
    snapshot = _Snapshot()
    root = ctx.root
    if task.id in QUALITY:
        settings = _quality_inputs(task, ctx, config, snapshot)
    elif task.id == API_ID:
        _static_file(snapshot, root, config.api_baseline)
        for relative in config.api_paths:
            _static_path(root, relative)
        # The provider's own discovery determines module names and source membership.
        # Names reflect package boundaries, including ancestor __init__.py presence.
        for name, path in sorted(_sources(root, config.api_paths, allow_missing=True).items()):
            _static_file(snapshot, root, path.relative_to(root).as_posix())
            snapshot.entries.append((name, path.relative_to(root).as_posix()))
        settings = {"paths": config.api_paths, "baseline": config.api_baseline}
    else:
        if not config.performance_baseline or not config.performance_report:
            raise ValueError("missing comparison inputs")
        baseline = _static_file(snapshot, root, config.performance_baseline)
        report = _static_file(snapshot, root, config.performance_report)
        if baseline.samefile(report):
            raise ValueError("performance inputs alias each other")
        settings = {
            "baseline": config.performance_baseline,
            "report": config.performance_report,
            "maximum": config.performance_max_regression_percent,
            "budgets": {name: asdict(budget) for name, budget in config.performance_budgets.items()},
        }
    return {"entries": snapshot.entries, "settings": settings}


def _fingerprint(task: Task, ctx: RepositoryContext, config: Config) -> str | None:
    if task.id in STATIC:
        try:
            return _sha(
                {
                    "schema": CACHE_VERSION,
                    "version": __version__,
                    "python": [platform.python_implementation(), platform.python_version()],
                    "root": str(ctx.root),
                    "provider": task.id,
                    "scope": task.scope,
                    "scopes": [scope.path for scope in ctx.scopes],
                    "categories": task.categories,
                    "paths": task.paths,
                    "categoryModes": config.category_modes,
                    "scopeModes": config.scope_modes,
                    "severityThreshold": config.severity_threshold,
                    "inputs": _static_inputs(task, ctx, config),
                }
            )
        except (RegressionError, OSError, ValueError, RuntimeError, TypeError):
            return None
    return _ruff_fingerprint(task, ctx, config)


def _ruff_fingerprint(task: Task, ctx: RepositoryContext, config: Config) -> str | None:
    try:
        assert task.command
        executable = Path(task.command[0]).resolve(strict=True)
        with executable.open("rb") as stream:
            magic = stream.read(4)
        if magic not in NATIVE_MAGIC and not magic.startswith(b"MZ"):
            return None  # scripts, shims and environment-manager commands can run arbitrary code
        snapshot = _Snapshot()
        snapshot.file(executable, str(executable))
        targets = task.paths or (ruff_targets(ctx) if task.id == "ruff" else ["."])
        if any(set(Path(target).parts) & IGNORED for target in targets):
            return None
        _external_inputs(snapshot, ctx.root)

        def fail(error: OSError) -> None:
            raise error

        for folder, directories, filenames in os.walk(ctx.root, onerror=fail):
            directory = Path(folder)
            for name in directories:
                path = directory / name
                if path.is_symlink() or (name == ".git" and directory != ctx.root):
                    raise ValueError("symlink or nested Git directory")
            directories[:] = sorted(name for name in directories if name not in IGNORED)
            snapshot.entries.append((directory.relative_to(ctx.root).as_posix(), "directory"))
            for filename in sorted(filenames):
                path = directory / filename
                snapshot.file(path, path.relative_to(ctx.root).as_posix())
                if filename in ("pyproject.toml", "ruff.toml", ".ruff.toml"):
                    _check_configuration(path)

        return _sha(
            {
                "schema": CACHE_VERSION,
                "version": __version__,
                "system": platform.platform(),
                "environment": dict(os.environ),
                "root": str(ctx.root),
                "provider": task.id,
                "command": task.command,
                "targets": targets,
                "scope": task.scope,
                "scopes": [scope.path for scope in ctx.scopes],
                "categories": task.categories,
                "paths": task.paths,
                "config": {
                    "categoryModes": config.category_modes,
                    "scopeModes": config.scope_modes,
                    "severityThreshold": config.severity_threshold,
                    "timeoutSeconds": config.timeout_seconds,
                },
                "entries": snapshot.entries,
            }
        )
    except (OSError, ValueError, TypeError, RuntimeError, AttributeError):
        return None


def _finding(data: Any, task: Task) -> Finding:
    if not isinstance(data, dict):
        raise ValueError("invalid cached finding")
    for key in ("provider", "category", "type", "severity", "message", "fingerprint", "id"):
        if not isinstance(data.get(key), str):
            raise ValueError("invalid cached finding")
    if (
        data["provider"] != task.id
        or data["category"] not in task.categories
        or data["severity"] not in SEVERITY_ORDER
        or data.get("baseline_state") is not None
        or not isinstance(data.get("metadata"), dict)
    ):
        raise ValueError("invalid cached finding identity")
    for key in ("rule_id", "title", "file", "scope", "remediation", "documentation_url"):
        if data.get(key) is not None and not isinstance(data[key], str):
            raise ValueError("invalid cached finding text")
    for key in ("line", "column"):
        if data.get(key) is not None and type(data[key]) is not int:
            raise ValueError("invalid cached finding location")
    finding = Finding(**data)
    expected = Finding(**{**data, "fingerprint": "", "id": ""})
    if finding.fingerprint != expected.fingerprint or finding.id != expected.id:
        raise ValueError("invalid cached finding fingerprint")
    return finding


def _read(path: Path, key: str, task: Task, config: Config) -> HealthResult | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ENTRY_BYTES:
            return None
        entry = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entry, dict) or entry.get("key") != key:
            return None
        payload = entry["result"]
        if not isinstance(payload, dict) or entry.get("checksum") != _sha(payload):
            return None
        if not isinstance(payload.get("findings"), list):
            return None
        findings = [_finding(item, task) for item in payload["findings"]]
        status = payload.get("status")
        expected = (
            "pass"
            if not findings
            else (
                "fail"
                if any(SEVERITY_ORDER[f.severity] >= SEVERITY_ORDER[config.severity_threshold] for f in findings)
                else "warn"
            )
        )
        command, duration = payload.get("command"), payload.get("durationMs")
        message = payload.get("message")
        if task.id in QUALITY:
            valid_command = command is None and message is None and all(f.type != "analysis-failed" for f in findings)
        elif task.id in STATIC:
            valid_command = command is None and isinstance(message, str)
        else:
            valid_command = (
                isinstance(command, list)
                and all(isinstance(part, str) for part in command)
                and command[:1] == task.command
                and message is None
            )
        if status != expected or not valid_command or type(duration) is not int or duration < 0:
            return None
        return HealthResult(
            task.id,
            task.name,
            task.category,
            status,
            findings=findings,
            message=message,
            command=command,
            scope=task.scope,
            configured=task.configured,
            executed=False,
            reason=task.reason,
            paths=task.paths,
            commands=[command] if command else [],
            tool_version=task.version,
            diagnostic=task.diagnostic,
            depends_on=task.depends_on,
            cache_hit=True,
            cached_duration_ms=duration,
        )
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def _write(path: Path, key: str, result: HealthResult) -> None:
    if result.status not in ("pass", "warn", "fail") or not result.executed:
        return
    if result.provider in QUALITY:
        if result.command is not None or result.commands or result.message is not None:
            return
        if any(finding.type == "analysis-failed" for finding in result.findings):
            return
    elif result.provider in STATIC:
        if result.command is not None or result.commands or not isinstance(result.message, str):
            return
    elif result.message or not result.command:
        return
    payload = {
        "status": result.status,
        "findings": [asdict(finding) for finding in result.findings],
        "command": result.command,
        "message": result.message,
        "durationMs": result.duration_ms,
    }
    temporary: Path | None = None
    try:
        data = _encoded({"key": key, "result": payload, "checksum": _sha(payload)})
        if len(data) > MAX_ENTRY_BYTES:
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        os.replace(temporary, path)
    except (OSError, ValueError, TypeError):
        pass
    finally:
        if temporary is not None:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)


def cached_execution(
    task: Task, ctx: RepositoryContext, config: Config, execute: Callable[[], list[HealthResult]]
) -> list[HealthResult]:
    if not eligible(task, config):
        return execute()
    try:
        directory = _cache_directory(ctx.root)
    except (OSError, ValueError, RuntimeError):
        return execute()
    key = _fingerprint(task, ctx, config)
    if key is None:
        return execute()
    path = directory / (_sha([str(ctx.root), task.id, task.scope, task.paths]) + ".json")
    if (cached := _read(path, key, task, config)) is not None and key == _fingerprint(task, ctx, config):
        return [cached]
    results = execute()
    if len(results) == 1 and key == _fingerprint(task, ctx, config):
        _write(path, key, results[0])
    return results
