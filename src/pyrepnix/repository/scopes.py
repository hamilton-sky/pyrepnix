"""Workspace scopes: the root and the member packages of a repository."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pyrepnix.repository.toml import TOMLDecodeError, load_toml

MAX_DEPTH = 3


@dataclass(frozen=True)
class Scope:
    path: str
    """Posix path relative to the repository root; `.` for the root."""
    name: str
    has_tests: bool


def scope_of(path: str | None, scopes: list[Scope]) -> str | None:
    """The path of the scope whose folder is the longest prefix of `path`."""
    if path is None:
        return None
    best = "."
    for scope in scopes:
        if scope.path != "." and path.startswith(scope.path + "/") and (best == "." or len(scope.path) > len(best)):
            best = scope.path
    return best


def _string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _expand(root: Path, patterns: list[str]) -> set[str]:
    found: set[str] = set()
    for pattern in patterns:
        try:
            matches = list(root.glob(pattern))
        except (ValueError, NotImplementedError, OSError):
            continue
        for match in matches:
            try:
                rel = match.resolve().relative_to(root).as_posix()
            except (ValueError, OSError):
                continue
            found.add(rel)
    return found


def _workspace_members(root: Path, workspace: dict[str, Any], diagnostics: list[str]) -> list[str] | None:
    members = workspace.get("members", [])
    exclude = workspace.get("exclude", [])
    if not _string_list(members) or not _string_list(exclude):
        diagnostics.append("[tool.uv.workspace] members must be a list of strings")
        return None
    chosen = _expand(root, members) - _expand(root, exclude)
    return sorted(rel for rel in chosen if rel != "." and (root / rel / "pyproject.toml").is_file())


def _walked_members(files: list[str]) -> list[str]:
    found: set[str] = set()
    for rel in files:
        parts = rel.split("/")
        if parts[-1] != "pyproject.toml" or not 2 <= len(parts) <= MAX_DEPTH + 1:
            continue
        if any(part.startswith(".") for part in parts[:-1]):
            continue
        found.add("/".join(parts[:-1]))
    return sorted(found)


def _name(folder: Path, fallback: str) -> str:
    try:
        name = load_toml(folder / "pyproject.toml").get("project", {}).get("name")
    except (TOMLDecodeError, UnicodeDecodeError, OSError, AttributeError):
        return fallback
    return name if isinstance(name, str) and name else fallback


def detect_scopes(
    root: Path, pyproject: dict[str, Any], files: list[str], test_files: list[str]
) -> tuple[list[Scope], list[str]]:
    diagnostics: list[str] = []
    tool = pyproject.get("tool", {})
    uv = tool.get("uv", {}) if isinstance(tool, dict) else {}
    workspace = uv.get("workspace") if isinstance(uv, dict) else None
    members: list[str] | None = None
    if isinstance(workspace, dict):
        members = _workspace_members(root, workspace, diagnostics)
    if members is None:
        members = _walked_members(files)
    root_project = pyproject.get("project", {})
    root_name = root_project.get("name") if isinstance(root_project, dict) else None
    names = {".": root_name if isinstance(root_name, str) and root_name else root.name}
    for rel in members:
        names[rel] = _name(root / rel, rel.rsplit("/", 1)[-1])
    skeleton = [Scope(rel, names[rel], False) for rel in [".", *members]]
    owners = {scope_of(test, skeleton) for test in test_files}
    scopes = [Scope(s.path, s.name, s.path in owners) for s in skeleton]
    return scopes, diagnostics
