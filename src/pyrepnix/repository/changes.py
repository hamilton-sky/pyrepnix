"""Read the files changed in a git work tree. Every git call goes through run_command, never a shell."""

from __future__ import annotations

from pathlib import Path

from pyrepnix.runners.command import MAX_OUTPUT, CommandResult, run_command


class ChangedFilesError(Exception):
    """git is missing, the folder is not a work tree, the base is not a commit, or a git call failed."""


def _tail(result: CommandResult) -> str:
    lines = result.output.strip().splitlines()[-5:]
    return " | ".join(line.strip() for line in lines) or "no output"


def _git(root: Path, timeout: float, *args: str) -> CommandResult:
    return run_command(["git", *args], root, timeout)


def _collect(root: Path, timeout: float, *args: str) -> set[str]:
    result = _git(root, timeout, *args)
    if result.timed_out:
        raise ChangedFilesError(f"git {args[0]} timed out after {timeout:g}s")
    if result.spawn_error is not None or result.exit_code != 0:
        raise ChangedFilesError(f"git {' '.join(args)} failed: {result.spawn_error or _tail(result)}")
    if len(result.stdout) >= MAX_OUTPUT or "\ufffd" in result.stdout:
        raise ChangedFilesError("git file list is too long or could not be decoded safely")
    return {Path(part).as_posix() for part in result.stdout.split("\0") if part}


def changed_files(root: Path, base: str | None = None, timeout: float = 60) -> list[str]:
    if base is not None and base.startswith("-"):
        raise ChangedFilesError(f"BASE must be a git commit, not an option: '{base}'")
    inside = _git(root, timeout, "rev-parse", "--is-inside-work-tree")
    if inside.spawn_error is not None:
        raise ChangedFilesError(f"--changed needs git, which could not be started: {inside.spawn_error}")
    if inside.timed_out:
        raise ChangedFilesError(f"git rev-parse timed out after {timeout:g}s")
    if inside.exit_code != 0 or inside.stdout.strip() != "true":
        raise ChangedFilesError(f"--changed needs a git work tree; {root} is not inside one")
    if base is not None:
        verified = _git(root, timeout, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
        if verified.timed_out:
            raise ChangedFilesError(f"git rev-parse timed out after {timeout:g}s")
        if verified.exit_code != 0:
            raise ChangedFilesError(f"'{base}' is not a valid git commit")
    found = _collect(root, timeout, "diff", "--name-only", "-z", "--relative")
    found |= _collect(root, timeout, "diff", "--cached", "--name-only", "-z", "--relative")
    found |= _collect(root, timeout, "ls-files", "--others", "--exclude-standard", "-z")
    if base is not None:
        found |= _collect(root, timeout, "diff", "--name-only", "-z", "--relative", f"{base}...HEAD", "--")
    return sorted(found)
