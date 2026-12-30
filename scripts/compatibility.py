"""Read-only compatibility checks against pinned upstream repositories. Run from an installed checkout."""

from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from pyrepnix.runners.command import run_command

MANIFEST = Path(__file__).with_suffix(".json")


@dataclass(frozen=True)
class Project:
    repository: str
    revision: str
    manager: str
    scopes: int
    required_active: frozenset[str]


def load_projects(path: Path = MANIFEST) -> tuple[Project, ...]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty compatibility matrix")
    projects = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"repository", "revision", "manager", "scopes", "requiredActive"}:
            raise ValueError(f"Invalid compatibility entry: {row}")
        repo, revision, manager, scopes, providers = (
            row["repository"],
            row["revision"],
            row["manager"],
            row["scopes"],
            row["requiredActive"],
        )
        if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo, re.ASCII):
            raise ValueError(f"Invalid repository: {repo}")
        if any(part in {".", ".."} for part in repo.split("/")) or repo.casefold() in seen:
            raise ValueError(f"Duplicate or invalid repository: {repo}")
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError(f"{repo}: expected a full commit SHA")
        if not isinstance(manager, str) or not manager or type(scopes) is not int or scopes < 1:
            raise ValueError(f"{repo}: invalid detection expectations")
        if (
            not isinstance(providers, list)
            or not providers
            or any(not isinstance(provider, str) or not provider for provider in providers)
            or len(set(providers)) != len(providers)
        ):
            raise ValueError(f"{repo}: invalid active provider expectations")
        projects.append(Project(repo, revision, manager, scopes, frozenset(providers)))
        seen.add(repo.casefold())
    return tuple(projects)


def select_projects(projects: tuple[Project, ...], names: list[str]) -> tuple[Project, ...]:
    if not names:
        return projects
    unknown = set(names) - {project.repository for project in projects}
    if unknown:
        raise ValueError(f"Unknown compatibility project(s): {', '.join(sorted(unknown))}")
    return tuple(project for project in projects if project.repository in names)


def run(root: Path, *argv: str, allowed: tuple[int, ...] = (0,)) -> str:
    result = run_command(list(argv), root, 180, {"GIT_TERMINAL_PROMPT": "0"})
    if result.exit_code not in allowed or result.truncated:
        raise RuntimeError(f"{root.name}: {argv} failed: {result.spawn_error or result.output or 'timeout'}")
    return result.stdout.strip()


def fetch(root: Path, project: Project) -> None:
    run(root, "git", "init", "-q")
    for attempt in range(3):
        try:
            run(
                root,
                "git",
                "fetch",
                "-q",
                "--depth=1",
                f"https://github.com/{project.repository}.git",
                project.revision,
            )
            break
        except RuntimeError:
            if attempt == 2:
                raise
            sleep(2**attempt)
    run(root, "git", "checkout", "-q", "--detach", "FETCH_HEAD")
    if run(root, "git", "rev-parse", "HEAD") != project.revision:
        raise RuntimeError(f"{project.repository}: unexpected checkout")


def verify_project(base: Path, project: Project) -> str:
    root = base / project.repository
    root.mkdir(parents=True)
    fetch(root, project)
    # Run the installed CLI from outside the target. Never install or import upstream code.
    cli = (sys.executable, "-I", "-m", "pyrepnix", "-C", str(root))
    if run(root, "git", "status", "--porcelain", "--ignored"):
        raise RuntimeError(f"{project.repository}: initial checkout was dirty")
    audit = json.loads(run(base, *cli, "audit", "--format", "json"))
    check = json.loads(run(base, *cli, "check", "--plan", "--format", "json", allowed=(0, 2)))
    plan = json.loads(run(base, *cli, "setup", "--plan", "--format", "json"))
    detected = audit["repository"]
    active = {p["id"] for c in audit["categories"] for p in c["providers"] if p["state"] == "active"}
    if detected["envManager"] != project.manager or detected["diagnostics"] or not detected["testFiles"]:
        raise RuntimeError(f"{project.repository}: unexpected detection {detected}")
    if len(audit["scopes"]) != project.scopes or project.required_active - active:
        raise RuntimeError(
            f"{project.repository}: {len(audit['scopes'])} scopes, missing {project.required_active - active}"
        )
    if check["kind"] != "pyrepnix-check-plan" or not isinstance(check["tasks"], list):
        raise RuntimeError(f"{project.repository}: unexpected check plan {check}")
    if plan["kind"] != "pyrepnix-setup-plan" or plan["envManager"] != project.manager or plan["conflicts"]:
        raise RuntimeError(f"{project.repository}: unexpected setup plan {plan}")
    if run(root, "git", "status", "--porcelain", "--ignored"):
        raise RuntimeError(f"{project.repository}: read-only commands changed the checkout")
    return f"Passed {project.repository} at {project.revision[:10]} ({project.scopes} scopes)"


def verify(base: Path, projects: tuple[Project, ...]) -> None:
    failures = []
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(verify_project, base, project): project for project in projects}
        for future in as_completed(futures):
            project = futures[future]
            try:
                print(future.result(), flush=True)
            except Exception as error:
                failures.append(project.repository)
                print(f"Failed {project.repository}: {error}", file=sys.stderr, flush=True)
    if failures:
        raise RuntimeError(
            f"{len(failures)} of {len(projects)} compatibility projects failed: {', '.join(sorted(failures))}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", action="append", default=[], help="Select a matrix OWNER/REPO; repeat for multiple"
    )
    parser.add_argument("--list", action="store_true", help="List selected pinned projects without fetching")
    args = parser.parse_args()
    try:
        projects = select_projects(load_projects(), args.project)
    except ValueError as error:
        parser.error(str(error))
    if args.list:
        for project in projects:
            print(f"{project.repository} {project.revision}")
        return
    with TemporaryDirectory() as tmp:
        verify(Path(tmp), projects)


if __name__ == "__main__":
    main()
