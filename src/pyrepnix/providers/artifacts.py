"""Opt-in inspection of freshly built Python distributions."""

from __future__ import annotations

import configparser
import os
import stat
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

from packaging.specifiers import InvalidSpecifier, SpecifierSet

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.execution import _python
from pyrepnix.runners.command import run_command

PROVIDER_ID = "package-artifacts"
MAX_METADATA = 1024 * 1024


def _finding(kind: str, file: str, message: str) -> Finding:
    return Finding(PROVIDER_ID, "package-health", kind, "error", message, f"{PROVIDER_ID}/{kind}", file=file)


def _safe_name(name: str) -> str:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name or not path.parts:
        raise ValueError(f"Unsafe archive member: {name!r}")
    return path.as_posix()


def _wheel_paths(archive: zipfile.ZipFile) -> set[str]:
    paths = set()
    for item in archive.infolist():
        name = _safe_name(item.filename)
        if stat.S_ISLNK(item.external_attr >> 16):
            raise ValueError(f"Wheel contains a symbolic link: {name}")
        if stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFDIR if item.is_dir() else stat.S_IFREG):
            raise ValueError(f"Wheel contains a non-regular member: {name}")
        if not item.is_dir():
            if name in paths:
                raise ValueError(f"Duplicate wheel member: {name}")
            paths.add(name)
    return paths


def _sdist_paths(path: Path) -> set[str]:
    with tarfile.open(path, "r:*") as archive:
        paths = set()
        for item in archive:
            name = _safe_name(item.name)
            if not (item.isfile() or item.isdir()):
                raise ValueError(f"Source distribution contains a non-regular member: {name}")
            if item.isfile():
                parts = PurePosixPath(name).parts
                if len(parts) < 2:
                    raise ValueError(f"Source distribution has no enclosing directory: {name}")
                relative = "/".join(parts[1:])
                if relative in paths:
                    raise ValueError(f"Duplicate source member: {relative}")
                paths.add(relative)
        return paths


def _package_sources(inp: RunInput) -> dict[str, str]:
    """Conventional src layouts, flat packages and named single-file modules."""
    files = set(inp.ctx.files)
    project = inp.ctx.pyproject.get("project", {})
    name = str(project.get("name", "")).replace("-", "_")
    sources = {}
    for file in files:
        path = PurePosixPath(file)
        if path.suffix not in (".py", ".pyi") and path.name != "py.typed":
            continue
        if path.parts[0] == "src" and len(path.parts) > 1:
            sources[file] = "/".join(path.parts[1:])
        elif path.parts[0] not in ("tests", "test", "docs", "scripts", "examples") and (
            f"{path.parts[0]}/__init__.py" in files or path.parts[0] == name or file == f"{name}.py"
        ):
            sources[file] = file
    return sources


def _installed_names(paths: set[str]) -> set[str]:
    result = set()
    for path in paths:
        parts = PurePosixPath(path).parts
        if parts[0].endswith(".data") and len(parts) >= 3 and parts[1] in ("purelib", "platlib"):
            result.add("/".join(parts[2:]))
        elif not parts[0].endswith((".dist-info", ".data")):
            result.add(path)
    return result


def _metadata(archive: zipfile.ZipFile, paths: set[str], filename: str) -> bytes | None:
    names = [path for path in paths if path.endswith(f".dist-info/{filename}")]
    if not names:
        return None
    if len(names) != 1 or archive.getinfo(names[0]).file_size > MAX_METADATA:
        raise ValueError(f"Invalid wheel {filename}")
    return archive.read(names[0])


def _metadata_findings(inp: RunInput, archive: zipfile.ZipFile, paths: set[str], wheel: Path) -> list[Finding]:
    findings = []
    project = inp.ctx.pyproject.get("project", {})
    raw = _metadata(archive, paths, "METADATA")
    if raw is None:
        raise ValueError("Wheel has no METADATA")
    metadata = BytesParser().parsebytes(raw)
    expected = project.get("requires-python")
    actual = metadata.get("Requires-Python")
    if expected and (not actual or SpecifierSet(expected) != SpecifierSet(actual)):
        findings.append(
            _finding("requires-python", wheel.name, f"Requires-Python is {actual!r}; expected {expected!r}.")
        )
    if actual:
        SpecifierSet(actual)
    groups = dict(project.get("entry-points", {}))
    groups.update({"console_scripts": project.get("scripts", {}), "gui_scripts": project.get("gui-scripts", {})})
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = lambda option: option  # type: ignore[method-assign,assignment]
    entries = _metadata(archive, paths, "entry_points.txt")
    if entries is not None:
        parser.read_string(entries.decode("utf-8"))
    for group, expected_entries in groups.items():
        for name, target in expected_entries.items():
            actual = parser.get(group, name, fallback=None)
            if actual != target:
                findings.append(
                    _finding(
                        "entry-point", wheel.name, f"Entry point {group}/{name} is {actual!r}; expected {target!r}."
                    )
                )
    return findings


def _suspicious(path: str, *, wheel: bool) -> bool:
    parts = PurePosixPath(path).parts
    if any(part in (".git", ".venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache") for part in parts):
        return True
    if parts[-1] == ".env" or parts[-1].startswith(".env.") or parts[-1].endswith((".pyc", ".pyo", ".pem", ".key")):
        return True
    return wheel and parts[0] in ("tests", "test", "docs", ".github", "examples", "scripts")


def _inspect(inp: RunInput, wheel: Path, sdist: Path) -> tuple[list[Finding], set[str]]:
    with zipfile.ZipFile(wheel) as archive:
        wheel_paths = _wheel_paths(archive)
        findings = _metadata_findings(inp, archive, wheel_paths, wheel)
    sdist_paths = _sdist_paths(sdist)
    installed = _installed_names(wheel_paths)
    for source, target in sorted(_package_sources(inp).items()):
        if target not in installed:
            findings.append(_finding("missing-wheel-source", source, f"Missing from wheel: {target}"))
        if source not in sdist_paths:
            findings.append(_finding("missing-sdist-source", source, f"Missing from source distribution: {source}"))
    for artifact, paths in ((wheel, wheel_paths), (sdist, sdist_paths)):
        for path in sorted(paths):
            if _suspicious(path, wheel=artifact == wheel):
                findings.append(_finding("development-file", path, f"Suspicious file in {artifact.name}: {path}"))
    budget = inp.config.max_wheel_size_mb
    if budget is not None and wheel.stat().st_size > budget * 1024 * 1024:
        findings.append(_finding("wheel-size", wheel.name, f"Wheel exceeds the configured {budget:g} MiB limit."))
    return findings, installed


def _imports(paths: set[str]) -> list[str]:
    modules = set()
    for path in paths:
        parts = PurePosixPath(path).parts
        if len(parts) == 1 and parts[0].endswith(".py"):
            modules.add(parts[0][:-3])
        elif len(parts) > 1 and parts[-1].endswith(".py"):
            modules.add(parts[0])
    return sorted(module for module in modules if module.isidentifier())


def _run(inp: RunInput) -> Outcome:
    outcome = Outcome()
    if not inp.config.package_build:
        outcome.error = "Package artifact verification is disabled."
        return outcome

    def execute(args: list[str], cwd: Path) -> bool:
        result = run_command(args, cwd, inp.timeout)
        outcome.commands.append(result)
        if result.exit_code != 0 or result.timed_out or result.spawn_error:
            detail = result.spawn_error or ("timed out" if result.timed_out else result.output[-2000:])
            outcome.error = f"Package artifact verification incomplete: {detail}"
            return False
        return True

    dist = inp.tmp / "package-artifacts"
    dist.mkdir()
    uv = inp.ctx.find_binary("uv")
    python = _python(inp.ctx)
    command = [uv, "build", "--out-dir", str(dist)] if uv else [python, "-m", "build", "--outdir", str(dist)]
    if not execute(command, inp.cwd):
        return outcome
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        outcome.error = "Package artifact verification incomplete: expected one fresh wheel and source distribution."
        return outcome
    try:
        outcome.findings, installed = _inspect(inp, wheels[0], sdists[0])
    except (
        OSError,
        ValueError,
        KeyError,
        zipfile.BadZipFile,
        tarfile.TarError,
        configparser.Error,
        InvalidSpecifier,
    ) as exc:
        outcome.error = f"Package artifact verification incomplete: {exc}"
        return outcome
    if inp.config.verify_install:
        env = inp.tmp / "artifact-environment"
        if not execute([python, "-m", "venv", str(env)], inp.tmp):
            return outcome
        interpreter = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not execute([str(interpreter), "-I", "-m", "pip", "install", str(wheels[0])], inp.tmp):
            return outcome
        if inp.config.verify_imports:
            modules = _imports(installed)
            if not modules:
                outcome.error = "Package artifact verification incomplete: no Python import candidates discovered."
                return outcome
            if not execute(
                [
                    str(interpreter),
                    "-I",
                    "-c",
                    "import importlib, sys; [importlib.import_module(m) for m in sys.argv[1:]]",
                    *modules,
                ],
                inp.tmp,
            ):
                return outcome
    outcome.message = "Inspected fresh wheel and source distribution."
    return outcome


PACKAGE_ARTIFACTS = Provider(
    id=PROVIDER_ID,
    name="Package artifacts",
    category="package-health",
    packages=(),
    binary=None,
    description="Builds and inspects fresh wheel and source distributions, optionally installing them.",
    docs="https://packaging.python.org/en/latest/",
    run=_run,
    applies=lambda ctx: ctx.is_python,
    configured_check=lambda ctx, config: config.package_build,
)
