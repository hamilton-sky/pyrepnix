"""In-process recovery for setup's bounded set of repository files."""

from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pyrepnix.repository.files import write_atomic


class TransactionError(Exception):
    """A tracked path is unsafe, inaccessible or changed unexpectedly."""


def safe_path(root: Path, name: str) -> Path:
    relative = Path(name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise TransactionError(f"{name} is not a safe repository-relative path")
    path = root / relative
    for parent in reversed(path.parents):
        if parent == root or root not in parent.parents:
            continue
        try:
            mode = parent.lstat().st_mode
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(mode):
            raise TransactionError(f"{parent.relative_to(root)} is a symlink or not a directory")
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return path
    if not stat.S_ISREG(mode):
        raise TransactionError(f"{name} is a symlink or not a regular file")
    return path


@dataclass(frozen=True)
class FileState:
    content: bytes | None
    mode: int | None = None


def snapshot(root: Path, name: str) -> FileState:
    try:
        path = safe_path(root, name)
        before = path.lstat()
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise TransactionError(f"{name} is not a regular file")
            content = handle.read()
        after = safe_path(root, name).lstat()
        if (
            before.st_ino != after.st_ino
            or before.st_dev != after.st_dev
            or before.st_mtime_ns != after.st_mtime_ns
            or before.st_ctime_ns != after.st_ctime_ns
        ):
            raise TransactionError(f"{name} changed while reading")
        return FileState(content, stat.S_IMODE(after.st_mode))
    except FileNotFoundError:
        return FileState(None)
    except OSError as error:
        raise TransactionError(f"cannot read {name}: {error}") from error


class SetupTransaction:
    """Track initial states and compare expected contents before restoring files."""

    def __init__(self, root: Path, names: tuple[str, ...]) -> None:
        self.root = root
        self.original = {name: snapshot(root, name) for name in names}
        self.expected = self.original.copy()
        self.created_dirs: list[Path] = []

    def write(self, name: str, old: bytes | None, new: bytes) -> None:
        current = snapshot(self.root, name)
        if current != self.expected[name] or current.content != old:
            raise TransactionError(f"{name} changed during the operation")
        path = safe_path(self.root, name)
        try:
            for parent in reversed(path.parents):
                if self.root in parent.parents and not parent.exists():
                    parent.mkdir()
                    self.created_dirs.append(parent)
        except OSError as error:
            raise TransactionError(f"cannot create parent directory for {name}: {error}") from error
        problem = write_atomic(path, old, new)
        if problem:
            raise TransactionError(problem)
        # Keep the exact intended bytes even if an intervening edit occurs.
        self.expected[name] = FileState(new, current.mode)
        actual = snapshot(self.root, name)
        if actual.content != new:
            raise TransactionError(f"{name} changed after the write")
        self.expected[name] = actual

    def observe(self) -> dict[str, FileState]:
        return {name: snapshot(self.root, name) for name in self.original}

    def backup(self, name: str, state: FileState, label: str) -> Path:
        """Save a private copy before recovering potentially concurrent installer changes."""
        directory = Path(tempfile.mkdtemp(prefix="pyrepnix-recovery-")).resolve()
        if directory == self.root or self.root in directory.parents:
            directory.rmdir()
            raise TransactionError("recovery directory is inside the repository")
        filename = Path(name).name
        if state.content is None:
            path = directory / f"{label}-{filename}.absent"
            path.write_text("File was absent.\n", encoding="utf-8")
        else:
            path = directory / f"{label}-{filename}"
            with path.open("xb") as handle:
                handle.write(state.content)
                handle.flush()
                os.fsync(handle.fileno())
        return path

    def rollback(self) -> list[str]:
        """Restore only paths whose current state matches the recorded expected state."""
        messages = []
        for name, old in self.original.items():
            expected = self.expected[name]
            if old == expected:
                continue
            try:
                if snapshot(self.root, name) != expected:
                    raise TransactionError(f"{name} changed after the write")
                path = safe_path(self.root, name)
                if old.content is None:
                    path.unlink()
                else:
                    problem = write_atomic(path, expected.content, old.content)
                    if problem:
                        raise TransactionError(problem)
                    if old.mode is not None:
                        path.chmod(old.mode)
                messages.append(f"Rolled back {name}.")
            except (OSError, TransactionError) as error:
                messages.append(f"Could not safely roll back {name} ({error}).")
        for parent in reversed(self.created_dirs):
            try:
                safe_path(self.root, str(parent.relative_to(self.root) / "unused"))
                parent.rmdir()
            except (OSError, TransactionError):
                continue
        return messages
