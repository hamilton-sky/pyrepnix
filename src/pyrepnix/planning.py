"""Plan health checks without running providers."""

from __future__ import annotations

import shutil
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from pyrepnix.config.settings import Config, CustomCheck, Probe
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.plugins import providers_for
from pyrepnix.providers.base import Provider, detect, install_hint, resolve_command
from pyrepnix.providers.catalog import PROVIDERS_BY_ID, test_command
from pyrepnix.providers.imports import ISOLATED_IMPORTS, directory_error, select_modules, suggestions
from pyrepnix.providers.probes import plan_probe
from pyrepnix.providers.testing import hypothesis_scopes
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.repository.impact import scope_impact
from pyrepnix.repository.scopes import scope_of

ROOT_CONFIG_FILES = frozenset(
    {
        "pyproject.toml",
        "Pipfile",
        "Pipfile.lock",
        "hatch.toml",
        "pytest.ini",
        ".coveragerc",
        ".gitignore",
        "uv.lock",
        "poetry.lock",
        "pdm.lock",
        "setup.cfg",
        "tox.ini",
        "ruff.toml",
        ".ruff.toml",
        "mypy.ini",
        "pyrepnix.toml",
        ".pre-commit-config.yaml",
    }
)


def _root_config(path: str) -> bool:
    if path.startswith("requirements/"):
        return True
    if "/" in path:
        return False
    # Conservatively include unfamiliar root configuration and lock files.
    return (
        path in ROOT_CONFIG_FILES
        or path.startswith("requirements")
        or path.endswith((".toml", ".ini", ".cfg", ".lock", ".yaml", ".yml"))
    )


def expanded_by(changed: Collection[str] | None) -> list[str]:
    return sorted(p for p in changed or () if _root_config(p))


@dataclass
class Task:
    id: str
    name: str
    categories: tuple[str, ...]
    provider: Provider | None = None
    command: list[str] | None = None
    custom: CustomCheck | None = None
    unavailable: str | None = None
    scope: str | None = None
    paths: list[str] | None = None
    skip: str | None = None
    configured: bool = True
    reason: str = ""
    version: str | None = None
    probe: Probe | None = None
    diagnostic: dict[str, Any] = field(default_factory=dict)
    tests: Task | None = None
    """The pytest task whose run this coverage task shares (one suite run, two results)."""
    require_property: bool = False
    exclusive: bool = False

    @property
    def category(self) -> str:
        """Report a provider once, under its first selected category."""
        return self.categories[0]

    @property
    def depends_on(self) -> tuple[str, ...]:
        if self.custom is not None:
            return self.custom.depends_on
        if self.provider is not None:
            return self.provider.depends_on
        return ()

    @property
    def parts(self) -> tuple[Task, ...]:
        """The reporting tasks that execute together."""
        return (self.tests, self) if self.tests is not None else (self,)


def _changed_paths(provider: Provider, ctx: RepositoryContext, kept: list[str]) -> list[str]:
    suffixes = provider.file_types or ()
    found = [p for p in kept if "*" in suffixes or p.endswith(suffixes)]
    if provider.id == "bandit":
        source = set(ctx.source_files)
        found = [p for p in found if p in source]
    return [f"./{p}" if p.startswith("-") else p for p in found]


def _import_tasks(ctx: RepositoryContext, config: Config, target: str, preview: bool) -> list[Task]:
    tasks = []
    for suite, files in select_modules(ctx, config, target).items():
        info: dict[str, Any] = {"importSuite": suite.directory, "importCwd": suite.cwd, "importPath": list(suite.paths)}
        for directory in (suite.cwd, *suite.paths):
            error = directory_error(ctx.root, directory)
            if error:
                break
        if preview:
            info["candidatePaths"] = suggestions(ctx, config, suite, files)
        label = "Isolated imports" if suite.directory == "." else f"Isolated imports ({suite.directory})"
        tasks.append(
            Task(
                ISOLATED_IMPORTS.id,
                label,
                ("tests",),
                ISOLATED_IMPORTS,
                command=[],
                paths=files,
                reason="explicit isolated import check",
                unavailable=error,
                diagnostic=info,
            )
        )
    return tasks or [
        Task(
            ISOLATED_IMPORTS.id,
            ISOLATED_IMPORTS.name,
            ("tests",),
            ISOLATED_IMPORTS,
            paths=[],
            unavailable="No matching test modules to import.",
            reason="empty import selection",
        )
    ]


def _probe_tasks(ctx: RepositoryContext, config: Config, selected: str) -> list[Task]:
    tasks = []
    for probe in config.probes:
        if selected and probe.id != selected:
            continue
        command, skip, unavailable = plan_probe(probe, ctx)
        tasks.append(
            Task(
                f"probe/{probe.id}",
                f"Probe {probe.id}",
                ("tests",),
                command=command,
                probe=probe,
                reason="explicit platform probe",
                skip=skip,
                unavailable=unavailable,
                diagnostic={
                    "probe": probe.id,
                    "cwd": probe.cwd,
                    "platforms": probe.platforms,
                    "timeoutSeconds": probe.timeout,
                },
            )
        )
    return tasks or [
        Task(
            "probes",
            "Platform probes",
            ("tests",),
            configured=False,
            unavailable=f"No matching platform probes: {selected or 'none configured'}",
            reason="empty probe selection",
        )
    ]


def plan_tasks(
    ctx: RepositoryContext,
    config: Config,
    only: str | Collection[str] | None = None,
    changed: Collection[str] | None = None,
    isolated_imports: str | None = None,
    probes: str | None = None,
    *,
    preview: bool = False,
) -> tuple[list[Task], list[str]]:
    """Choose what to run. Returns the tasks and the required categories with no active provider.

    `only` is one category, several, or None for all. An empty collection selects nothing.
    `changed` (paths relative to the root) narrows file-level providers and per-scope pytest to what changed,
    unless a root config file is among them: then everything runs as without it.
    """
    if isolated_imports is not None:
        return _import_tasks(ctx, config, isolated_imports, preview), []
    if probes is not None:
        return _probe_tasks(ctx, config, probes), []
    expanded = expanded_by(changed)
    narrow = changed is not None and not expanded
    kept: list[str] = []
    affected: dict[str, str] | None = None
    if changed is not None and narrow:
        kept = sorted(p for p in changed if ctx.has_file(p))
        affected = scope_impact(ctx, changed)
    scoped_tests: dict[str, set[str]] = {"tests": set(), "property-testing": set()}
    wanted: frozenset[str] | None = None if only is None else frozenset([only] if isinstance(only, str) else only)
    tasks: list[Task] = []
    covered: set[str] = set()
    workspace = len(ctx.scopes) > 1
    paths: list[str | None] = [s.path for s in ctx.scopes] or [None]
    hypothesis = detect(PROVIDERS_BY_ID["hypothesis"], ctx, config).active
    property_scopes = hypothesis_scopes(ctx) if hypothesis else set()
    property_paths = {
        path
        for path in paths
        if (path or ".") in property_scopes
        and config.mode("property-testing", path) != "off"
        and (
            wanted is not None
            or config.mode("property-testing", path) == "required"
            or config.mode("tests", path) != "off"
        )
    }
    for provider in providers_for(config):
        if provider.run is None:
            continue
        detection = detect(provider, ctx, config)
        requested_binary = provider.id in config.infrastructure_tools and provider.id not in config.disabled_providers
        requested_browser = (
            provider.id.startswith("playwright-")
            and provider.category in config.browser_suites
            and provider.id not in config.disabled_providers
            and provider is PROVIDERS_BY_ID.get(provider.id)
        )
        if not detection.active and not (requested_binary or requested_browser):
            continue
        # Hypothesis executes inside pytest, including when property-testing is the only selection.
        offered = (
            (*provider.categories, "property-testing")
            if provider.id == "pytest" and property_paths
            else provider.categories
        )
        categories = tuple(
            c
            for c in offered
            if (wanted is None or c in wanted) and any(config.mode(c, path) != "off" for path in paths)
        )
        if not categories:
            continue
        if workspace and provider.id == "pytest":
            # Count eligible scopes before --changed narrows the run, even if none changed.
            for category in categories:
                scoped_tests[category] = {
                    s.path
                    for s in ctx.scopes
                    if s.has_tests
                    and config.mode(category, s.path) != "off"
                    and (category != "property-testing" or s.path in property_paths)
                }
            categories = tuple(c for c in categories if scoped_tests[c])
            if not categories:
                continue
        covered.update(categories)
        command = resolve_command(provider, ctx)
        unavailable = None
        if command is None:
            package = provider.packages[0] if provider.packages else provider.binary
            unavailable = (
                f"{provider.name} is declared but its `{provider.binary}` command was not found. "
                f"Install the project's dev dependencies, or run: {install_hint(ctx, str(package))}"
            )
        if requested_browser and (command is None or not detection.installed):
            unavailable = "Install pytest-playwright in the project environment and provision the selected browser."
        if requested_binary and command is None:
            unavailable = f"Install {provider.name} and make its executable available on PATH."
        reason = "full check"
        if changed is not None:
            if provider.file_types is not None or (workspace and provider.id == "pytest"):
                reason = f"full check because {', '.join(expanded)} changed" if expanded else "matching changed files"
            else:
                reason = "whole-project check"
        if provider.id == "performance" and config.performance_run:
            reason = "run pytest-benchmark and compare with baseline"
        if workspace and provider.id == "pytest":
            for scope in ctx.scopes:
                scope_categories = tuple(c for c in categories if scope.path in scoped_tests[c])
                if not scope_categories or (affected is not None and scope.path not in affected):
                    continue
                tasks.append(
                    Task(
                        f"{provider.id}@{scope.path}",
                        provider.name,
                        scope_categories,
                        provider,
                        command,
                        unavailable=unavailable,
                        scope=scope.path,
                        configured=detection.configured,
                        reason=affected[scope.path] if affected is not None else reason,
                        require_property="property-testing" in scope_categories
                        and (
                            wanted is not None
                            or config.strict
                            or config.verify_coverage
                            or config.mode("property-testing", scope.path) == "required"
                        ),
                    )
                )
            continue
        task = Task(
            provider.id,
            provider.name,
            categories,
            provider,
            command,
            unavailable=unavailable,
            configured=detection.configured,
            reason=reason,
            exclusive=provider.id == "performance" and config.performance_run,
            require_property=provider.id == "pytest"
            and "property-testing" in categories
            and (
                wanted is not None
                or config.strict
                or config.verify_coverage
                or any(config.mode("property-testing", path) == "required" for path in paths)
            ),
        )
        if provider.id == "test-command":
            task.command = test_command(ctx, config)
            if not task.command:
                task.unavailable = "tests.report needs a custom test command or runner script."
        if narrow and provider.file_types is not None:
            task.paths = _changed_paths(provider, ctx, kept)
            if not task.paths:
                task.paths = None
                task.skip = f"no changed file matches {provider.name}"
        tasks.append(task)
    for custom in config.custom_checks:
        if config.mode(custom.category) == "off" or (wanted is not None and custom.category not in wanted):
            continue
        covered.add(custom.category)
        tasks.append(
            Task(
                custom.id,
                custom.name,
                (custom.category,),
                custom=custom,
                command=custom.command,
                reason="custom check for the whole project",
            )
        )
    for task in tasks:
        if task.command and (task.custom or task.id == "test-command"):
            executable = task.command[0]
            candidate = str(ctx.root / executable) if "/" in executable or "\\" in executable else executable
            if not shutil.which(candidate):
                task.unavailable = f"{task.name} could not start: {executable} was not found or executable."
    tasks = _share_test_run(tasks)
    missing = [
        c
        for c in CATEGORY_IDS
        if c not in covered
        and (wanted is None or c in wanted)
        and (
            config.mode(c) == "required"
            or (
                c
                in (
                    "property-testing",
                    "api-compatibility",
                    "performance",
                    "monorepo",
                    "framework",
                    "interactions",
                    "visual-regression",
                    "runtime-accessibility",
                )
                and wanted is not None
                and any(config.mode(c, path) != "off" for path in paths)
            )
        )
    ]
    for scope in ctx.scopes:
        for category in CATEGORY_IDS:
            if config.scope_modes.get(scope.path, {}).get(category) != "required":
                continue
            if wanted is not None and category not in wanted:
                continue
            if affected is not None:
                if category in ("tests", "property-testing") and scope.path not in affected:
                    continue
                if category in ("lint", "format") and not any(
                    p.endswith((".py", ".pyi")) and scope_of(p, ctx.scopes) == scope.path for p in kept
                ):
                    continue
            if category not in covered or (
                category in scoped_tests and workspace and scope.path not in scoped_tests[category]
            ):
                missing.append(f"{category}@{scope.path}")
    if (
        config.package_build
        and (wanted is None or "package-health" in wanted)
        and not any(task.id == "package-artifacts" for task in tasks)
    ):
        missing.append("package-health/build")
    if config.organization_policy:
        limits = config.organization_policy["effective"]
        planned_ids = {part.id for task in tasks for part in task.parts}
        if any(key.startswith("min-") for key in limits) and "coverage" not in planned_ids:
            missing.append("coverage/budget")
        if "max-complexity" in limits and "complexity" not in planned_ids:
            missing.append("lint/complexity")
    return tasks, missing


def _share_test_run(tasks: list[Task]) -> list[Task]:
    """pytest and coverage.py both run the suite; when both are planned, run it once under coverage.

    Only for a single-package run: in a workspace pytest runs once per scope and coverage once at the root.
    """
    by_id = {t.id: t for t in tasks if t.provider is not None}
    pytest, coverage = by_id.get("pytest"), by_id.get("coverage")
    if pytest is None or coverage is None:
        return tasks
    if pytest.unavailable or coverage.unavailable or pytest.skip or coverage.skip or pytest.scope or coverage.scope:
        return tasks
    coverage.tests = pytest
    pytest.reason += " (shared with coverage)"
    coverage.reason += " (shared with pytest)"
    return [t for t in tasks if t is not pytest]
