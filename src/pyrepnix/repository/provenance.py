"""Best-effort, pre-run inputs for machine reports. No tool probes or environment dumps."""

from __future__ import annotations

import hashlib
import os
import platform
import stat
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

from pyrepnix.repository.changes import ChangedFilesError, changed_files
from pyrepnix.repository.detect import RepositoryContext, normalize_name
from pyrepnix.runners.command import MAX_OUTPUT, run_command


def _digest(path: Path) -> str:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return "deleted"
    digest = hashlib.sha256()
    if stat.S_ISLNK(mode):
        digest.update(os.fsencode(os.readlink(path)))
    elif stat.S_ISREG(mode):
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(128 * 1024), b""):
                digest.update(block)
    else:
        raise ValueError("unsupported input")
    return f"{mode:o}:{digest.hexdigest()}"


def git_state(root: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"revision": None, "dirty": None, "dirtyFingerprint": None}
    revision = run_command(["git", "rev-parse", "--verify", "HEAD"], root, 10)
    if revision.exit_code != 0:
        return result
    result["revision"] = revision.stdout.strip()
    try:
        paths = changed_files(root, timeout=10)
        result["dirty"] = bool(paths)
        if paths:
            # Include the index too, even if the working copy has since reverted to HEAD.
            index = run_command(["git", "diff", "--cached", "--raw", "-z", "--no-abbrev", "--relative"], root, 10)
            if index.exit_code != 0 or len(index.stdout) >= MAX_OUTPUT:
                return result
            digest = hashlib.sha256(index.stdout.encode())
            for path in paths:
                digest.update(f"{path}\0{_digest(root / path)}\0".encode())
            result["dirtyFingerprint"] = digest.hexdigest()
    except (OSError, ChangedFilesError, ValueError):
        pass  # A partial fingerprint must never identify a tree.
    return result


def environment() -> dict[str, Any]:
    data: dict[str, Any] = {
        "python": platform.python_version(),
        "os": platform.system(),
        "machine": platform.machine(),
    }
    if os.environ.get("GITHUB_ACTIONS") == "true":
        data["githubRunId"] = os.environ.get("GITHUB_RUN_ID")
        data["githubJob"] = os.environ.get("GITHUB_JOB")
    for key, field in (("PYREPNIX_CI_QUEUE_MS", "queueMs"), ("PYREPNIX_CI_EXECUTION_MS", "executionMs")):
        value = os.environ.get(key, "")
        if value.isdecimal() and len(value) < 16:
            data.setdefault("ciTiming", {})[field] = int(value)
    return data


def installed_versions(ctx: RepositoryContext) -> dict[Path, dict[str, str]]:
    """Index distributions beside known Python executables, without running project code."""
    bins = {Path(sys.executable).parent}
    if ctx.venv_bin:
        bins.add(ctx.venv_bin)
    versions: dict[Path, dict[str, str]] = {}
    for folder in bins:
        prefix = folder.parent
        sites = [prefix / "Lib/site-packages", *prefix.glob("lib/python*/site-packages")]
        packages: dict[str, str] = {}
        for dist in metadata.distributions(path=[str(site) for site in sites]):
            try:
                name = dist.metadata["Name"]
                if name and dist.version:
                    packages[normalize_name(name)] = dist.version
            except (KeyError, OSError, ValueError):
                continue
        versions[folder] = packages
    return versions
