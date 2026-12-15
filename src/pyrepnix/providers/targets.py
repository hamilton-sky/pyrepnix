"""Pick which paths to hand to tools that need explicit targets."""

from __future__ import annotations

import re
import shlex
from pathlib import PurePosixPath

from pyrepnix.providers.base import usage_text
from pyrepnix.repository.detect import RepositoryContext


def source_targets(ctx: RepositoryContext) -> list[str]:
    """Top-level directories and files holding production Python code (tests excluded)."""
    if any(f.startswith("src/") for f in ctx.source_files):
        return ["src"]
    tops: list[str] = []
    for rel in ctx.source_files:
        head = rel.split("/", 1)[0]
        if head in ("tests", "test", "docs", "examples", "scripts") or head.startswith("."):
            continue
        if head not in tops:
            tops.append(head)
    return tops or ["."]


def all_targets(ctx: RepositoryContext) -> list[str]:
    targets = source_targets(ctx)
    if targets == ["."]:
        return targets
    for name in ("tests", "test"):
        if any(f.startswith(f"{name}/") for f in ctx.test_files) and name not in targets:
            targets.append(name)
    return targets


def automation_paths(ctx: RepositoryContext, invocation: str, whole_repo: str | None = None) -> list[str]:
    """The paths the project's own automation hands a tool, so pyrepnix checks what the project checks.

    `invocation` is a regex for the command (e.g. `ruff\\s+check`); the words after it on that line are
    the arguments. Returns [] when the tool is never invoked with paths, or when any invocation (or
    `whole_repo`, e.g. a pre-commit hook) covers the whole repository: the caller then uses ".".
    """
    text = usage_text(ctx)
    if whole_repo and re.search(whole_repo, text, re.MULTILINE):
        return []
    paths: list[str] = []
    for match in re.finditer(rf"{invocation}(?P<args>[^\n;&|#)]*)", text):
        try:
            words = shlex.split(match.group("args"))
        except ValueError:
            words = match.group("args").split()
        found = [w.rstrip("/") for w in words if not w.startswith("-") and _repo_path(ctx, w)]
        if not found or "." in found:
            return []  # this invocation lints everything ruff finds
        paths.extend(p for p in found if p not in paths)
    return paths


def _repo_path(ctx: RepositoryContext, word: str) -> bool:
    if not word or word.startswith(("/", "$", "~")) or ".." in PurePosixPath(word).parts:
        return False
    word = word.rstrip("/") or "."
    if word == ".":
        return True
    path = ctx.root / word
    return path.is_dir() or (path.is_file() and word.endswith((".py", ".pyi")))


def ruff_targets(ctx: RepositoryContext) -> list[str]:
    """`ruff check src tests` in CI means the project lints src and tests, not every scratch folder."""
    return automation_paths(ctx, r"\bruff\s+check\b", whole_repo=r"id:\s*ruff\b") or ["."]
