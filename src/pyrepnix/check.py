"""`pyrepnix check`: run every active provider and build one report."""

from __future__ import annotations

import tempfile
import time
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pyrepnix import __version__, verification
from pyrepnix.config.baseline import matches_test_result, missing_baseline_checks, read_baseline_entries
from pyrepnix.config.settings import Config, CustomCheck
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.models import TEST_CATEGORIES, Finding, HealthResult, Status, severity_at_least
from pyrepnix.planning import (
    ROOT_CONFIG_FILES,
    _root_config,
)
from pyrepnix.planning import Task as Task
from pyrepnix.planning import expanded_by as expanded_by
from pyrepnix.planning import plan_tasks as plan_tasks
from pyrepnix.plugins import validate_outcome
from pyrepnix.providers.base import Outcome, RunInput
from pyrepnix.providers.catalog import PROVIDERS_BY_ID, coverage_with_tests
from pyrepnix.providers.normalizers import generic_failure
from pyrepnix.providers.probes import run_probe
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.repository.provenance import environment, git_state, installed_versions
from pyrepnix.repository.scopes import scope_of
from pyrepnix.result_cache import cached_execution, eligible
from pyrepnix.runners.command import run_command
from pyrepnix.scheduler import schedule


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
    def cache_hits(self) -> int:
        return sum(result.cache_hit for result in self.results)

    @property
    def status(self) -> str:
        return "error" if self.exit_code == 2 else "findings" if self.exit_code == 1 else "healthy"

    @property
    def test_evidence(self) -> str:
        states = {r.test_evidence for r in self.results if r.category in TEST_CATEGORIES}
        if "incomplete" in states or any(c.split("@")[0] in TEST_CATEGORIES for c in self.missing_required):
            return "incomplete"
        return "verified" if states == {"verified"} else "unknown"

    @property
    def test_counts(self) -> dict[str, int] | None:
        totals: Counter[str] = Counter()
        for result in self.results:
            if result.category in TEST_CATEGORIES and result.test_counts:
                totals.update(result.test_counts.to_dict())
        return dict(totals) if totals else None

    def test_summary(self) -> str:
        if not any(r.category in TEST_CATEGORIES for r in self.results) and self.test_evidence != "incomplete":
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
                "cacheHits": self.cache_hits,
                "missingRequired": self.missing_required,
                "exitCode": self.exit_code,
            },
            "results": [r.to_dict(only_new) for r in self.results],
        }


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


def _execute(
    task: Task, ctx: RepositoryContext, config: Config, tmp: Path, force_fresh: bool = False, verify: bool = False
) -> list[HealthResult]:
    slow = task.category in TEST_CATEGORIES or task.category == "coverage"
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
                depends_on=task.depends_on,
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
                depends_on=task.depends_on,
            )
        ]
    tests_outcome: Outcome | None = None
    try:
        task_tmp = Path(tempfile.mkdtemp(dir=tmp))
        if task.probe is not None:
            assert task.command
            outcome = run_probe(task.probe, task.command, ctx.root)
        elif task.custom is not None:
            outcome = _run_custom(task.custom, ctx, timeout)
        elif task.tests is not None:
            assert task.command is not None
            tests_outcome, outcome = coverage_with_tests(
                RunInput(ctx, config, task.command, timeout, task_tmp, require_property=task.tests.require_property)
            )
        else:
            assert task.provider is not None and task.provider.run is not None and task.command is not None
            outcome = task.provider.run(
                RunInput(
                    ctx,
                    config,
                    verification.observed_command(task, task.command) if verify else task.command,
                    timeout,
                    task_tmp,
                    task.scope,
                    task.paths,
                    task.require_property,
                    force_fresh=force_fresh or (verify and task.id in ("ruff", "ruff-format")),
                )
            )
            if any(task.provider is plugin for plugin in config.plugins):
                validate_outcome(task.provider, outcome)
                task.diagnostic["plugin"] = True
        results = [_result(task, outcome, ctx, config)]
        if verify:
            verification.collect(task, outcome, results[0], ctx, config)
        if task.tests is not None and tests_outcome is not None:
            results.insert(0, _result(task.tests, tests_outcome, ctx, config))
            if verify:
                verification.collect(task.tests, tests_outcome, results[0], ctx, config)
        return results
    except (Exception, SystemExit) as error:  # broken parsers or plugin results must not take down the run
        return [
            _result(part, Outcome(error=f"{part.name} failed unexpectedly: {error!r}"), ctx, config)
            for part in task.parts
        ]


def _result(task: Task, outcome: Outcome, ctx: RepositoryContext, config: Config) -> HealthResult:
    provider = _provider_id(task)
    if any(c.truncated for c in outcome.commands):
        outcome.error = "Provider output exceeded the capture limit. Evidence is incomplete."
    duration = sum(c.duration_ms for c in outcome.commands)
    command = outcome.commands[0].args if outcome.commands else None
    # Keep the replay command stable. The complete argv (including the private
    # temporary report path) remains available in commands for provenance.
    if provider in ("pytest", "coverage") and command and command[-1].startswith("--junitxml="):
        command = command[:-1]
    if provider == "unittest" and command and len(command) >= 3 and Path(command[1]).name == "_unittest_worker.py":
        command = [command[0], "-m", "unittest", "discover", *command[3:]]
    kept = []
    for finding in outcome.findings:
        if finding.type == "check-failed" or (
            provider == "pytest" and finding.category == "tests" and task.category == "property-testing"
        ):
            finding.category = task.category
        if finding.category not in task.categories:
            continue
        if len(ctx.scopes) > 1:
            finding.with_scope(task.scope if task.scope is not None else scope_of(finding.file, ctx.scopes))
            # A live benchmark with no resolvable node ID has no report file.
            # Never silently discard it when only member scopes enable performance.
            unscoped_measurement = provider == "performance" and config.performance_run and finding.scope is None
            if not unscoped_measurement and config.mode(finding.category, finding.scope) == "off":
                continue
        kept.append(finding)
    outcome.findings = kept
    if (
        task.diagnostic.get("plugin")
        and outcome.test_counts
        and not kept
        and (outcome.test_counts.failed or outcome.test_counts.errored)
    ):
        outcome.error = outcome.error or "Plugin reported failed tests without corresponding selected findings."
    if task.category in TEST_CATEGORIES and outcome.test_counts is not None and not outcome.test_counts.executed:
        outcome.error = outcome.error or f"{task.name} executed no tests."
    if provider in ("pytest", "unittest") and outcome.warning and not outcome.findings:
        outcome.error = outcome.error or outcome.warning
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
        depends_on=task.depends_on,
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
    cache: bool = False,
    verify_previous: bool = False,
) -> HealthRun:
    baseline_entries = read_baseline_entries(ctx.root, config.baseline_path) if use_baseline else None
    baseline = set(baseline_entries) if baseline_entries is not None else None
    previous_entries = (
        read_baseline_entries(ctx.root, config.baseline_path)
        if verify_previous and not use_baseline
        else baseline_entries
    )
    tasks, missing = plan_tasks(ctx, config, only, changed, isolated_imports, probes)
    state = git_state(ctx.root) if provenance else {}
    env = environment() if provenance else {}
    if provenance:
        versions = installed_versions(ctx)
        for task in tasks:
            for part in [task, task.tests] if task.tests else [task]:
                if (
                    part.provider
                    and part.provider is PROVIDERS_BY_ID.get(part.provider.id)
                    and part.provider.builtin
                    and part.id != "test-command"
                ):
                    part.version = __version__
                elif part.provider and part.command and part.provider.packages:
                    part.version = versions.get(Path(part.command[0]).parent, {}).get(part.provider.packages[0])
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="pyrepnix-") as tmp:

        def execute(task: Task) -> list[HealthResult]:
            previous = bool(
                previous_entries
                and changed is None
                and only is None
                and probes is None
                and isolated_imports is None
                and len(ctx.scopes) > 1
                and any(entry.get("provider") == _provider_id(task) for entry in previous_entries.values())
            )
            verify = any(verification.enabled(config, part, previous) for part in task.parts)
            if cache and not verify:
                return cached_execution(
                    task, ctx, config, lambda: _execute(task, ctx, config, Path(tmp), force_fresh=eligible(task))
                )
            return _execute(task, ctx, config, Path(tmp), verify=verify)

        results = schedule(tasks, config.jobs, execute)
    if probes is None and isolated_imports is None:
        missing = list(dict.fromkeys([*missing, *verification.missing_coverage(ctx, config, results, only, changed)]))
    if previous_entries and only is None and probes is None and isolated_imports is None and changed is None:
        if len(ctx.scopes) > 1:
            missing = list(
                dict.fromkeys([*missing, *verification.missing_previous_files(previous_entries, ctx, results)])
            )
        for provider, category, scope in missing_baseline_checks(previous_entries, results):
            message = (
                "Previous baseline findings could not be rechecked. Enable the provider and supply complete evidence."
            )
            result = next((r for r in results if matches_test_result(r, provider, scope)), None)
            if result is not None:
                result.status = "error"
                result.message = message
                continue
            results.append(
                HealthResult(
                    provider,
                    provider,
                    category,
                    "error",
                    message=message,
                    scope=scope,
                    available=False,
                    reason="missing previous baseline check",
                )
            )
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
        or any(result.incomplete or result.status == "skipped" for result in results)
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
    errors = sum(1 for r in results if r.incomplete)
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
            "cache": cache,
            "strict": config.strict,
            "verifyCoverage": config.verify_coverage,
            **({"organizationPolicy": config.organization_policy} if config.organization_policy else {}),
        },
    )
