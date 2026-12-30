"""Local change selection relative to a successfully checked clean Git commit."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pyrepnix import __version__
from pyrepnix.config.settings import Config
from pyrepnix.planning import plan_tasks
from pyrepnix.repository.changes import ChangedFilesError, changed_files
from pyrepnix.repository.detect import MAX_FILES, RepositoryContext, detect_repository
from pyrepnix.runners.command import run_command


def _git(root: Path, *args: str) -> str:
    result = run_command(["git", *args], root, 30)
    if result.exit_code or result.exit_code is None or result.truncated or "\ufffd" in result.stdout:
        raise ValueError("Git state unavailable")
    return result.stdout.strip()


def _clean_head(root: Path) -> str | None:
    if _git(root, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none"):
        return None
    return _git(root, "rev-parse", "--verify", "HEAD")


@dataclass(frozen=True)
class Selection:
    base: str | None = None
    paths: list[str] | None = None
    reason: str = "full check (no usable checkpoint)"
    checkpoint: Path | None = None
    head: str | None = None

    def record(self, root: Path) -> None:
        if not self.head or not self.checkpoint:
            return
        path = self.checkpoint
        try:
            if _clean_head(root) != self.head:
                return
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                stream.write(self.head.encode("ascii"))
            try:
                os.replace(stream.name, path)
            finally:
                Path(stream.name).unlink(missing_ok=True)
        except (ValueError, OSError):
            return


def _inputs(ctx: RepositoryContext, config: Config, category: str | None) -> list[object]:
    # Git ignores files that may still be visible to PyRepnix. Never narrow
    # where discovery and Git disagree or index flags can hide working edits.
    listing = _git(ctx.root, "ls-files", "-v", "-z", "--cached", "--others", "--exclude-standard")
    known = set()
    for item in listing.split("\0"):
        if not item:
            continue
        if item[:2] not in ("H ", "? "):
            raise ValueError("Unreliable Git index")
        known.add(item[2:])
    if len(ctx.files) >= MAX_FILES or set(ctx.files) - known:
        raise ValueError("Untracked discovery inputs")
    tasks, missing = plan_tasks(ctx, config, category, preview=True)
    signature: list[object] = [missing]
    for task in tasks:
        binary = None
        if task.command and Path(task.command[0]).is_absolute():
            info = Path(task.command[0]).stat()
            binary = (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)
        signature.append([task.id, task.scope, task.categories, task.command, task.unavailable, task.version, binary])
    return signature


def select(
    root: Path,
    category: str | None,
    strict: bool,
    baseline: bool,
    *,
    ctx: RepositoryContext | None = None,
    config: Config | None = None,
) -> Selection:
    """Narrow only ordinary Python edits. Deletions and metadata changes need a full plan."""
    fallback = Selection()
    try:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        if not cache.is_absolute() or _git(root, "rev-parse", "--show-prefix"):
            return fallback
        inputs = _inputs(ctx or detect_repository(root), config or Config(), category)
        identity = json.dumps([__version__, str(root), category, strict, baseline, inputs])
        filename = hashlib.sha256(identity.encode()).hexdigest()
        directory = (cache / "pyrepnix" / "incremental-v1").resolve()
        if directory.is_relative_to(root):
            return fallback
        checkpoint = directory / filename
        head = _clean_head(root)
        fallback = Selection(checkpoint=checkpoint, head=head)
        if not checkpoint.is_file() or checkpoint.is_symlink() or checkpoint.stat().st_size > 64:
            return fallback
        base = checkpoint.read_text(encoding="ascii")
        if not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", base):
            return fallback
        _git(root, "merge-base", "--is-ancestor", base, "HEAD")
        paths = changed_files(root, base, 30)
        if _git(root, "diff", "--no-renames", "--diff-filter=DT", "--name-only", base, "--"):
            return fallback
        for path in map(Path, paths):
            if (
                path.suffix != ".py"
                or path.name in {"__init__.py", "setup.py", "conftest.py"}
                or not (root / path).is_file()
                or (root / path).is_symlink()
            ):
                return fallback
        return Selection(base, paths, f"{len(paths)} changed paths since {base[:12]}", checkpoint, head)
    except (OSError, ValueError, RuntimeError, ChangedFilesError):
        return fallback
