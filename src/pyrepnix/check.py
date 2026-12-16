"""`pyrepnix check`: run every active provider and build one report."""

from __future__ import annotations

import shutil
import tempfile
import time
from collections import Counter
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pyrepnix import __version__
from pyrepnix.config.baseline import read_baseline
from pyrepnix.config.settings import Config, CustomCheck, Probe
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.models import Finding, HealthResult, Status, severity_at_least
from pyrepnix.providers.base import Outcome, Provider, RunInput, detect, install_hint, resolve_command
from pyrepnix.providers.catalog import PROVIDERS, coverage_with_tests, test_command
from pyrepnix.providers.imports import ISOLATED_IMPORTS, directory_error, select_modules, suggestions
from pyrepnix.providers.normalizers import generic_failure
from pyrepnix.providers.probes import plan_probe, run_probe
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.repository.provenance import environment, git_state, installed_versions
from pyrepnix.repository.scopes import scope_of
from pyrepnix.runners.command import run_command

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
class HealthRun:
    ctx: RepositoryContext
    results: list[HealthResult]
    exit_code: int
    new_findings: int = 0
    existing_findings: int = 0
    resolved_findings: int | None = 0
    errors: int = 0
    missing_required: list[str] = field(default_factory=list)
    baseline_used: bool = False
    repository_state: dict[str, Any] = field(default_factory=dict)
    inputs: dict[str, Any] = field(default_factory=dict)
    environment: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0

    @property
    def findings(self) -> list[Finding]:
        return [f for r in self.results for f in r.findings]

    @property
    def status(self) -> str:
        return "error" if self.exit_code == 2 else "findings" if self.exit_code == 1 else "healthy"

    @property
    def test_evidence(self) -> str:
        states = {r.test_evidence for r in self.results if r.category == "tests"}
        if "incomplete" in states or any(c.split("@")[0] == "tests" for c in self.missing_required):
            return "incomplete"
        return "verified" if states == {"verified"} else "unknown"

    @property
    def test_counts(self) -> dict[str, int] | None:
        totals: Counter[str] = Counter()
        for result in self.results:
            if result.category == "tests" and result.test_counts:
                totals.update(result.test_counts.to_dict())
        return dict(totals) if totals else None

    def test_summary(self) -> str:
        if not any(r.category == "tests" for r in self.results) and self.test_evidence != "incomplete":
            return ""
        label = f"test evidence {self.test_evidence}"
        if counts := self.test_counts:
            label += f" ({counts['executed']} executed, {counts['skipped']} skipped in reports)"
        return label

    def to_dict(self, only_new: bool = False) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "tool": {"name": "pyrepnix", "version": __version__},
            "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "repository": {
                "root": str(self.ctx.root),
                "envManager": self.ctx.env_manager,
                "roles": self.ctx.roles,
                "frameworks": self.ctx.frameworks,
                **self.repository_state,
            },
            "inputs": self.inputs,
            "environment": self.environment,
            "summary": {
                "durationMs": self.duration_ms,
                "status": self.status,
                "testEvidence": self.test_evidence,
                "testCounts": self.test_counts,
                "findings": len(self.findings),
                "newFindings": self.new_findings,
                "existingFindings": self.existing_findings,
                "resolvedFindings": self.resolved_findings,
                "errors": self.errors,
                "missingRequired": self.missing_required,
                "exitCode": self.exit_code,
            },
            "results": [r.to_dict(only_new) for r in self.results],
        }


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

    @property
    def category(self) -> str:
        """Report a provider once, under its first selected category."""
        return self.categories[0]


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
    affected: set[str | None] | None = None
    if changed is not None and narrow:
        kept = sorted(p for p in changed if ctx.has_file(p))
        affected = {".", *(scope_of(p, ctx.scopes) for p in changed)}
    scoped_tests: set[str] = set()
    wanted: frozenset[str] | None = None if only is None else frozenset([only] if isinstance(only, str) else only)
    tasks: list[Task] = []
    covered: set[str] = set()
    workspace = len(ctx.scopes) > 1
    paths: list[str | None] = [s.path for s in ctx.scopes] or [None]
    for provider in PROVIDERS:
        detection = detect(provider, ctx, config)
        if not detection.active:
            continue
        categories = tuple(
            c
            for c in provider.categories
            if (wanted is None or c in wanted) and any(config.mode(c, path) != "off" for path in paths)
        )
        if not categories:
            continue
        if workspace and provider.id == "pytest":
            # Count eligible scopes before --changed narrows the run, even if none changed.
            scoped_tests = {s.path for s in ctx.scopes if s.has_tests and config.mode("tests", s.path) != "off"}
            if not scoped_tests:
                continue
        covered.update(categories)
        if provider.run is None:
            continue  # audit-only: runs as part of another provider (e.g. Hypothesis inside pytest)
        command = resolve_command(provider, ctx)
        unavailable = None
        if command is None:
            package = provider.packages[0] if provider.packages else provider.binary
            unavailable = (
                f"{provider.name} is declared but its `{provider.binary}` command was not found. "
                f"Install the project's dev dependencies, or run: {install_hint(ctx, str(package))}"
            )
        reason = "full check"
        if changed is not None:
            if provider.file_types is not None or (workspace and provider.id == "pytest"):
                reason = f"full check because {', '.join(expanded)} changed" if expanded else "matching changed files"
            else:
                reason = "whole-project check"
        if workspace and provider.id == "pytest":
            for scope in ctx.scopes:
                if scope.path not in scoped_tests or (affected is not None and scope.path not in affected):
                    continue
                tasks.append(
                    Task(
                        f"{provider.id}@{scope.path}",
                        provider.name,
                        categories,
                        provider,
                        command,
                        unavailable=unavailable,
                        scope=scope.path,
                        configured=detection.configured,
                        reason=("root or affected scope" if narrow else reason),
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
        c for c in CATEGORY_IDS if config.mode(c) == "required" and c not in covered and (wanted is None or c in wanted)
    ]
    for scope in ctx.scopes:
        for category in CATEGORY_IDS:
            if config.scope_modes.get(scope.path, {}).get(category) != "required":
                continue
            if wanted is not None and category not in wanted:
                continue
            if category not in covered or (category == "tests" and workspace and scope.path not in scoped_tests):
                missing.append(f"{category}@{scope.path}")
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


def _run_custom(custom: CustomCheck, ctx: RepositoryContext, timeout: float) -> Outcome:
    result = run_command(custom.command, ctx.root, timeout)
    if result.spawn_error:
        return Outcome(error=f"{custom.name} could not start: {result.spawn_error}", commands=[result])
    if result.timed_out:
        return Outcome(error=f"{custom.name} timed out.", commands=[result])
    if result.exit_code == 0:
        return Outcome(commands=[result])
    finding = generic_failure(
        custom.id, custom.category, result.output, f"{custom.name} failed (exit {result.exit_code})."
    )[0]
    finding.severity = custom.severity  # type: ignore[assignment]
    finding.metadata["command"] = " ".join(custom.command)
    return Outcome(findings=[finding], commands=[result])


def _provider_id(task: Task) -> str:
    return task.provider.id if task.provider is not None else task.id


def _execute(task: Task, ctx: RepositoryContext, config: Config, tmp: Path) -> list[HealthResult]:
    slow = task.category in ("tests", "coverage")
    timeout = float(config.tests_timeout_seconds if slow else config.timeout_seconds)
    provider = _provider_id(task)
    if task.skip:
        return [
            HealthResult(
                provider,
                task.name,
                task.category,
                "skipped",
                message=task.skip,
                scope=task.scope,
                configured=task.configured,
                available=not task.unavailable,
                reason=task.skip,
                diagnostic=task.diagnostic,
            )
        ]
    if task.unavailable:
        return [
            HealthResult(
                provider,
                task.name,
                task.category,
                "error",
                message=task.unavailable,
                scope=task.scope,
                configured=task.configured,
                available=False,
                reason=task.reason,
                paths=task.paths,
                diagnostic=task.diagnostic,
            )
        ]
    task_tmp = Path(tempfile.mkdtemp(dir=tmp))
    tests_outcome: Outcome | None = None
    try:
        if task.probe is not None:
            assert task.command
            outcome = run_probe(task.probe, task.command, ctx.root)
        elif task.custom is not None:
            outcome = _run_custom(task.custom, ctx, timeout)
        elif task.tests is not None:
            assert task.command is not None
            tests_outcome, outcome = coverage_with_tests(RunInput(ctx, config, task.command, timeout, task_tmp))
        else:
            assert task.provider is not None and task.provider.run is not None and task.command is not None
            outcome = task.provider.run(RunInput(ctx, config, task.command, timeout, task_tmp, task.scope, task.paths))
    except Exception as error:  # a broken parser must not take down the whole run
        outcome = Outcome(error=f"{task.name} failed unexpectedly: {error!r}")
        if task.tests is not None:
            tests_outcome = Outcome(error=f"{task.tests.name} failed unexpectedly: {error!r}")
    results = [_result(task, outcome, ctx, config)]
    if task.tests is not None and tests_outcome is not None:
        results.insert(0, _result(task.tests, tests_outcome, ctx, config))
    return results


def _result(task: Task, outcome: Outcome, ctx: RepositoryContext, config: Config) -> HealthResult:
    provider = _provider_id(task)
    duration = sum(c.duration_ms for c in outcome.commands)
    command = outcome.commands[0].args if outcome.commands else None
    # Keep the replay command stable. The complete argv (including the private
    # temporary report path) remains available in commands for provenance.
    if provider in ("pytest", "coverage") and command and command[-1].startswith("--junitxml="):
        command = command[:-1]
    kept = []
    for finding in outcome.findings:
        if finding.type == "check-failed":
            finding.category = task.category
        if finding.category not in task.categories:
            continue
        if len(ctx.scopes) > 1:
            finding.with_scope(task.scope if task.scope is not None else scope_of(finding.file, ctx.scopes))
            if config.mode(finding.category, finding.scope) == "off":
                continue
        kept.append(finding)
    outcome.findings = kept
    status: Status = "pass"
    if outcome.error:
        status = "error"
    elif outcome.findings:
        status = (
            "fail"
            if any(severity_at_least(f.severity, config.severity_threshold) for f in outcome.findings)
            else "warn"
        )
    elif outcome.warning:
        status = "warn"
    return HealthResult(
        provider,
        task.name,
        task.category,
        status,
        outcome.findings,
        duration,
        outcome.error or outcome.warning or outcome.message,
        command,
        task.scope,
        test_counts=outcome.test_counts,
        configured=task.configured,
        available=not any(c.spawn_error for c in outcome.commands),
        executed=any(not c.spawn_error for c in outcome.commands) if outcome.commands else not outcome.error,
        reason=task.reason,
        paths=task.paths,
        commands=[c.args for c in outcome.commands],
        tool_version=task.version,
        diagnostic=task.diagnostic,
    )


def run_check(
    ctx: RepositoryContext,
    config: Config,
    only: str | Collection[str] | None = None,
    use_baseline: bool = True,
    changed: Collection[str] | None = None,
    *,
    isolated_imports: str | None = None,
    probes: str | None = None,
    base: str | None = None,
    provenance: bool = True,
) -> HealthRun:
    baseline = read_baseline(ctx.root, config.baseline_path) if use_baseline else None
    tasks, missing = plan_tasks(ctx, config, only, changed, isolated_imports, probes)
    state = git_state(ctx.root) if provenance else {}
    env = environment() if provenance else {}
    if provenance:
        versions = installed_versions(ctx)
        for task in tasks:
            for part in [task, task.tests] if task.tests else [task]:
                if part.provider and part.provider.builtin and part.id != "test-command":
                    part.version = __version__
                elif part.provider and part.command and part.provider.packages:
                    part.version = versions.get(Path(part.command[0]).parent, {}).get(part.provider.packages[0])
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="pyrepnix-") as tmp, ThreadPoolExecutor(max_workers=config.jobs) as pool:
        results = [r for batch in pool.map(lambda t: _execute(t, ctx, config, Path(tmp)), tasks) for r in batch]
    order = {c: i for i, c in enumerate(CATEGORY_IDS)}
    results.sort(key=lambda r: (order.get(r.category, 99), r.provider))

    findings = [f for r in results for f in r.findings]
    new = existing = 0
    for finding in findings:
        if baseline is not None and finding.fingerprint in baseline:
            finding.baseline_state = "existing"
            existing += 1
        else:
            finding.baseline_state = "new"
            new += 1
    incomplete = (
        only is not None
        or probes is not None
        or isolated_imports is not None
        or changed is not None
        or bool(missing)
        or any(result.status in ("error", "skipped") for result in results)
    )
    resolved = (
        None
        if baseline is not None and incomplete
        else len(baseline - {f.fingerprint for f in findings})
        if baseline is not None
        else 0
    )
    counted = [
        f
        for f in findings
        if severity_at_least(f.severity, config.severity_threshold)
        and (baseline is None or config.baseline_fail_on == "all" or f.baseline_state == "new")
    ]
    errors = sum(1 for r in results if r.status == "error")
    exit_code = 2 if errors or missing else 1 if counted else 0
    return HealthRun(
        ctx=ctx,
        results=results,
        exit_code=exit_code,
        new_findings=new,
        existing_findings=existing,
        resolved_findings=resolved,
        errors=errors,
        missing_required=missing,
        baseline_used=baseline is not None,
        repository_state=state,
        environment=env,
        duration_ms=int((time.monotonic() - started) * 1000),
        inputs={
            "categories": [only] if isinstance(only, str) else sorted(only) if only is not None else None,
            "base": base,
            "changed": sorted(changed) if changed is not None else None,
            "expandedBy": expanded_by(changed),
            "configuration": sorted(p for p in ctx.files if _root_config(p) or Path(p).name in ROOT_CONFIG_FILES),
            "baseline": config.baseline_path if baseline is not None else None,
            "jobs": config.jobs,
            "testReport": config.test_report,
            "minExecuted": config.min_executed if config.test_report else None,
            "isolatedImports": isolated_imports,
            "probes": probes,
        },
    )
