"""Detect what kind of Python repository we are looking at, without changing it."""

from __future__ import annotations

import configparser
import contextlib
import os
import re
import shutil
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from pyrepnix.repository.scopes import Scope, detect_scopes
from pyrepnix.repository.toml import TOMLDecodeError, load_toml

IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    ".env",
    ".tox",
    ".nox",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "build",
    "dist",
    "site-packages",
    ".eggs",
}
MAX_FILES = 50_000
VENV_DIRS = (".venv", "venv", "env", ".env")
REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
WEB_FRAMEWORKS = {"django": "django", "flask": "flask", "fastapi": "fastapi", "starlette": "starlette"}


def normalize_name(name: str) -> str:
    """PEP 503 normalization, so `Pytest_Cov` and `pytest-cov` compare equal."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requirement_name(spec: str) -> str | None:
    spec = spec.strip()
    if not spec or spec.startswith(("#", "-", "git+", "http://", "https://")):
        return None
    match = REQ_NAME.match(spec)
    return normalize_name(match.group(1)) if match else None


@dataclass
class RepositoryContext:
    root: Path
    files: list[str]
    pyproject: dict[str, Any]
    env_manager: str
    env_manager_evidence: str
    dependencies: dict[str, list[str]]
    """Normalized distribution name -> where it was declared."""
    roles: list[str]
    frameworks: list[str]
    source_files: list[str]
    test_files: list[str]
    has_ci: bool
    workflow_files: list[str]
    venv_bin: Path | None
    setup_cfg: configparser.ConfigParser
    tox_ini: configparser.ConfigParser
    diagnostics: list[str] = field(default_factory=list)
    scopes: list[Scope] = field(default_factory=list)

    @cached_property
    def workspace_members(self) -> dict[str, RepositoryContext]:
        from pyrepnix.repository.workspace import member_contexts

        return member_contexts(self)

    @property
    def is_python(self) -> bool:
        return bool(self.source_files or self.test_files) or self.has_file("pyproject.toml")

    @property
    def tool(self) -> dict[str, Any]:
        tool = self.pyproject.get("tool", {})
        return tool if isinstance(tool, dict) else {}

    def has_file(self, name: str) -> bool:
        return name in self._file_set

    def declares(self, package: str) -> bool:
        return normalize_name(package) in self.dependencies

    def find_binary(self, binary: str) -> str | None:
        """Prefer the project's own virtual environment, then PATH."""
        if self.venv_bin is not None:
            for candidate in (binary, f"{binary}.exe"):
                path = self.venv_bin / candidate
                if path.is_file() and os.access(path, os.X_OK):
                    return str(path)
        return shutil.which(binary)

    def __post_init__(self) -> None:
        self._file_set = set(self.files)


def _walk(root: Path) -> list[str]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames if d not in IGNORED_DIRS and not d.endswith(".egg-info") and not d.startswith(".tox")
        )
        rel_dir = Path(dirpath).relative_to(root)
        for name in sorted(filenames):
            found.append((rel_dir / name).as_posix())
            if len(found) >= MAX_FILES:
                return found
    return found


def _metadata_shape(data: dict[str, Any]) -> None:
    """Validate the table and collection shapes used when detecting dependencies."""

    def table(parent: dict[str, Any], key: str, where: str) -> dict[str, Any]:
        value = parent.get(key, {})
        if not isinstance(value, dict):
            raise ValueError(f"{where} must be a table")
        return value

    def specs(value: Any, where: str, *, includes: bool = False) -> None:
        if not isinstance(value, list) or not all(
            isinstance(item, str)
            or (includes and isinstance(item, dict) and isinstance(item.get("include-group"), str))
            for item in value
        ):
            raise ValueError(f"{where} must be a dependency list")

    project = table(data, "project", "project")
    specs(project.get("dependencies", []), "project.dependencies")
    for group, value in table(project, "optional-dependencies", "project.optional-dependencies").items():
        specs(value, f"project.optional-dependencies.{group}")
    for group, value in table(data, "dependency-groups", "dependency-groups").items():
        specs(value, f"dependency-groups.{group}", includes=True)
    tool = table(data, "tool", "tool")
    poetry = table(tool, "poetry", "tool.poetry")
    for key in ("dependencies", "dev-dependencies"):
        table(poetry, key, f"tool.poetry.{key}")
    for group in table(poetry, "group", "tool.poetry.group"):
        group_data = table(poetry["group"], group, f"tool.poetry.group.{group}")
        table(group_data, "dependencies", f"tool.poetry.group.{group}.dependencies")
    uv = table(tool, "uv", "tool.uv")
    specs(uv.get("dev-dependencies", []), "tool.uv.dev-dependencies")
    pdm = table(tool, "pdm", "tool.pdm")
    for group, value in table(pdm, "dev-dependencies", "tool.pdm.dev-dependencies").items():
        specs(value, f"tool.pdm.dev-dependencies.{group}")


def collect_dependencies(root: Path, pyproject: dict[str, Any], files: list[str]) -> dict[str, list[str]]:
    deps: dict[str, list[str]] = {}

    def add(spec: str, origin: str) -> None:
        name = requirement_name(spec)
        if name:
            deps.setdefault(name, [])
            if origin not in deps[name]:
                deps[name].append(origin)

    project = pyproject.get("project", {})
    for spec in project.get("dependencies", []) or []:
        add(spec, "project.dependencies")
    for group, specs in (project.get("optional-dependencies", {}) or {}).items():
        for spec in specs:
            add(spec, f"project.optional-dependencies.{group}")
    for group, specs in (pyproject.get("dependency-groups", {}) or {}).items():  # PEP 735
        for spec in specs:
            if isinstance(spec, str):
                add(spec, f"dependency-groups.{group}")
    tool = pyproject.get("tool", {})
    poetry = tool.get("poetry", {}) if isinstance(tool, dict) else {}
    for key in ("dependencies", "dev-dependencies"):
        for name in poetry.get(key, {}) or {}:
            if name.lower() != "python":
                add(name, f"tool.poetry.{key}")
    for group, data in (poetry.get("group", {}) or {}).items():
        for name in (data or {}).get("dependencies", {}) or {}:
            add(name, f"tool.poetry.group.{group}")
    uv = tool.get("uv", {}) if isinstance(tool, dict) else {}
    for spec in uv.get("dev-dependencies", []) or []:
        add(spec, "tool.uv.dev-dependencies")
    pdm = tool.get("pdm", {}) if isinstance(tool, dict) else {}
    for group, specs in (pdm.get("dev-dependencies", {}) or {}).items():
        for spec in specs:
            add(spec, f"tool.pdm.dev-dependencies.{group}")
    for rel in files:
        name = rel.rsplit("/", 1)[-1]
        if "/" in rel and not rel.startswith("requirements/"):
            continue
        if (name.startswith("requirements") and name.endswith((".txt", ".in"))) or rel.startswith("requirements/"):
            try:
                text = (root / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line in text.splitlines():
                add(line, rel)
    return deps


def _env_manager(root: Path, files: set[str], tool: dict[str, Any]) -> tuple[str, str]:
    checks = [
        ("uv.lock", "uv"),
        ("poetry.lock", "poetry"),
        ("pdm.lock", "pdm"),
        ("Pipfile.lock", "pipenv"),
        ("Pipfile", "pipenv"),
    ]
    for marker, manager in checks:
        if marker in files:
            return manager, marker
    for section, manager in (("uv", "uv"), ("poetry", "poetry"), ("pdm", "pdm")):
        if section in tool:
            return manager, f"[tool.{section}] in pyproject.toml"
    hatch = tool.get("hatch")
    if isinstance(hatch, dict) and "envs" in hatch:
        return "hatch", "[tool.hatch.envs] in pyproject.toml"
    if "hatch.toml" in files:
        return "hatch", "hatch.toml"
    return "pip", "no lock file or tool section; assuming pip"


def _is_test_file(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    parts = rel.split("/")
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py" or "tests" in parts[:-1]


def _roles(pyproject: dict[str, Any], files: set[str], deps: dict[str, list[str]], frameworks: list[str]) -> list[str]:
    roles: list[str] = []
    project = pyproject.get("project", {})
    poetry = pyproject.get("tool", {}).get("poetry", {})
    if project.get("scripts") or poetry.get("scripts") or any(f.endswith("/__main__.py") for f in files):
        roles.append("cli")
    if "build-system" in pyproject or "setup.py" in files:
        roles.append("library")
    if frameworks:
        roles.append("web-app")
    if not roles:
        roles.append("application")
    return roles


def _read_ini(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    if path.is_file():
        with contextlib.suppress(configparser.Error):
            parser.read(path, encoding="utf-8")
    return parser


def detect_repository(root: Path) -> RepositoryContext:
    root = root.resolve()
    return _context(root, _walk(root))


def _context(root: Path, files: list[str], *, single_scope: bool = False) -> RepositoryContext:
    file_set = set(files)
    diagnostics: list[str] = []
    pyproject: dict[str, Any] = {}
    if "pyproject.toml" in file_set:
        try:
            pyproject = load_toml(root / "pyproject.toml")
            _metadata_shape(pyproject)
        except (TOMLDecodeError, UnicodeDecodeError, OSError) as error:
            diagnostics.append(f"pyproject.toml could not be parsed: {error}")
        except ValueError as error:
            diagnostics.append(f"pyproject.toml invalid metadata: {error}")
            pyproject = {}
    tool = pyproject.get("tool", {}) if isinstance(pyproject.get("tool"), dict) else {}
    deps = collect_dependencies(root, pyproject, files)
    manager, evidence = _env_manager(root, file_set, tool)
    test_files: list[str] = []
    source_files: list[str] = []
    for file in files:
        if file.endswith((".py", ".pyi")):
            (test_files if _is_test_file(file) else source_files).append(file)
    if single_scope:
        scopes = [Scope(".", root.name, bool(test_files))]
    else:
        scopes, scope_diagnostics = detect_scopes(root, pyproject, files, test_files)
        diagnostics.extend(scope_diagnostics)
    frameworks = sorted({fw for dep, fw in WEB_FRAMEWORKS.items() if dep in deps})
    if "manage.py" in file_set and "django" not in frameworks:
        frameworks.append("django")
    workflows = [f for f in files if f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml"))]
    venv_bin = None
    for name in VENV_DIRS:
        for sub in ("bin", "Scripts"):
            candidate = root / name / sub
            if candidate.is_dir():
                venv_bin = candidate
                break
        if venv_bin:
            break
    return RepositoryContext(
        root=root,
        files=files,
        pyproject=pyproject,
        env_manager=manager,
        env_manager_evidence=evidence,
        dependencies=deps,
        roles=_roles(pyproject, file_set, deps, frameworks),
        frameworks=frameworks,
        source_files=source_files,
        test_files=test_files,
        has_ci=bool(workflows),
        workflow_files=workflows,
        venv_bin=venv_bin,
        setup_cfg=_read_ini(root / "setup.cfg"),
        tox_ini=_read_ini(root / "tox.ini"),
        diagnostics=diagnostics,
        scopes=scopes,
    )
