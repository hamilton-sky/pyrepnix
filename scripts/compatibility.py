"""Read-only compatibility checks against pinned upstream repositories. Run from an installed checkout."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from pyrepnix.runners.command import run_command

# repository, revision, environment manager, number of scopes, expected active providers
PROJECTS = (
    ("fastapi/fastapi", "a9b888c8782b3b55113fabda9f56534857a81a05", "uv", 1, {"pytest", "ruff", "mypy"}),
    ("django/django", "f0c5318930dc1e3ec43fbba909c98e943210189c", "pip", 1, {"unittest"}),
    ("pallets/flask", "49943b5a94413a530761350f04e896f76e8d620e", "uv", 4, {"pytest", "ruff"}),
    ("psf/requests", "c184a0aa7339f34552864ca8adcd1b9b5191e9ea", "pip", 1, {"pytest", "coverage"}),
    ("pydantic/pydantic", "46d5cfee040fbf054d1cf761dc834b7c70bcdfbb", "uv", 2, {"pytest", "mypy"}),
    ("pallets/click", "fb0a8e1a6283e5267478120a6cc0a01909fff3b0", "uv", 11, {"pytest", "ruff"}),
)


def run(root: Path, *argv: str) -> str:
    result = run_command(list(argv), root, 180, {"GIT_TERMINAL_PROMPT": "0"})
    if result.exit_code != 0:
        raise RuntimeError(f"{root.name}: {argv} failed: {result.spawn_error or result.output or 'timeout'}")
    return result.stdout.strip()


def verify(base: Path) -> None:
    for repo, revision, manager, scopes, providers in PROJECTS:
        root = base / repo.split("/")[1]
        root.mkdir()
        run(root, "git", "init", "-q")
        run(root, "git", "fetch", "-q", "--depth=1", f"https://github.com/{repo}.git", revision)
        run(root, "git", "checkout", "-q", "--detach", "FETCH_HEAD")
        if run(root, "git", "rev-parse", "HEAD") != revision:
            raise RuntimeError(f"{repo}: unexpected checkout")
        # Run the installed CLI from outside the target. Never install or import upstream code.
        cli = (sys.executable, "-I", "-m", "pyrepnix", "-C", str(root))
        audit = json.loads(run(base, *cli, "audit", "--format", "json"))
        plan = json.loads(run(base, *cli, "setup", "--plan", "--format", "json"))
        detected = audit["repository"]
        active = {p["id"] for c in audit["categories"] for p in c["providers"] if p["state"] == "active"}
        if detected["envManager"] != manager or detected["diagnostics"] or not detected["testFiles"]:
            raise RuntimeError(f"{repo}: unexpected detection {detected}")
        if len(audit["scopes"]) != scopes or providers - active:
            raise RuntimeError(f"{repo}: {len(audit['scopes'])} scopes, missing {providers - active}")
        if plan["kind"] != "pyrepnix-setup-plan" or plan["envManager"] != manager or plan["conflicts"]:
            raise RuntimeError(f"{repo}: unexpected setup plan {plan}")
        if run(root, "git", "status", "--porcelain", "--ignored"):
            raise RuntimeError(f"{repo}: read-only commands changed the checkout")
        print(f"Passed {repo} at {revision[:10]} ({scopes} scopes)", flush=True)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        verify(Path(tmp))
