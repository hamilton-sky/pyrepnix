"""Verify required scope coverage using observed provider inputs and test evidence."""

from __future__ import annotations

import ast
import re
from collections.abc import Collection
from typing import Any

from pyrepnix.config.settings import Config
from pyrepnix.core.evidence import CoverageEvidence
from pyrepnix.core.models import HealthResult
from pyrepnix.planning import Task, expanded_by
from pyrepnix.providers.base import Outcome
from pyrepnix.providers.catalog import PROVIDERS_BY_ID
from pyrepnix.providers.testing import hypothesis_scopes
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.repository.impact import scope_impact
from pyrepnix.repository.scopes import scope_of
from pyrepnix.runners.command import run_command

FILE_CATEGORIES = frozenset({"lint", "format", "types"})


SCOPE_CATEGORIES = FILE_CATEGORIES | {"tests", "property-testing"}


def enabled(config: Config, task: Task, baseline: bool = False) -> bool:
    return baseline or (
        bool(SCOPE_CATEGORIES.intersection(task.categories))
        and (
            config.strict
            or config.verify_coverage
            or any(
                modes.get(category) == "required"
                for modes in config.scope_modes.values()
                for category in task.categories
            )
        )
    )


def _builtin(task: Task) -> bool:
    return task.provider is not None and task.provider is PROVIDERS_BY_ID.get(task.provider.id)


def observed_command(task: Task, command: list[str]) -> list[str]:
    """Collect actual formatter/type-checker inputs as part of the original invocation."""
    if not _builtin(task):
        return command
    if task.id == "ruff-format":
        return [*command, "--verbose"]
    if task.id == "mypy":
        return [*command, "--verbose", "--no-incremental"]
    return command


def _inventory(task: Task, outcome: Outcome, ctx: RepositoryContext, timeout: float) -> set[str] | None:
    if not outcome.commands or not _builtin(task):
        return None
    command = outcome.commands[0]
    paths: list[str]
    if task.id == "ruff":
        inventory = run_command([*command.args, "--show-files"], ctx.root, timeout)
        outcome.commands.append(inventory)
        if inventory.truncated or inventory.exit_code != 0 or inventory.spawn_error or inventory.timed_out:
            return None
        paths = inventory.stdout.splitlines()
    elif task.id == "ruff-format":
        paths = re.findall(r"format_path; path=(.+)$", command.stderr, re.MULTILINE)
    elif task.id == "mypy":
        paths = []
        for match in re.findall(
            r"Found source:\s+BuildSource\(path=('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")", command.stderr
        ):
            value = ast.literal_eval(match)
            if isinstance(value, str):
                paths.append(value)
    else:
        return None
    found = set()
    for value in paths:
        try:
            path = (ctx.root / value).resolve().relative_to(ctx.root).as_posix()
        except (ValueError, OSError):
            continue
        if ctx.has_file(path):
            found.add(path)
    return found


def _expected(ctx: RepositoryContext, category: str, scope: str, changed: Collection[str] | None) -> set[str]:
    files = ctx.source_files if category == "types" else [*ctx.source_files, *ctx.test_files]
    if changed is not None and category != "types":
        selected = {path.removeprefix("./") for path in changed}
        files = [file for file in files if file in selected]
    return {file for file in files if scope_of(file, ctx.scopes) == scope}


def collect(task: Task, outcome: Outcome, result: HealthResult, ctx: RepositoryContext, config: Config) -> None:
    executed = result.executed and not result.incomplete and result.status != "skipped"
    inventory = _inventory(task, outcome, ctx, float(config.timeout_seconds)) if executed else None
    for category in task.categories:
        for scope in ctx.scopes:
            if config.mode(category, scope.path) == "off" or (task.scope is not None and task.scope != scope.path):
                continue
            checked: tuple[str, ...] | None = None
            excluded: tuple[str, ...] = ()
            verified = False
            reason = "Provider does not expose verifiable scope coverage."
            if inventory is not None and category in FILE_CATEGORIES:
                checked = tuple(sorted(file for file in inventory if scope_of(file, ctx.scopes) == scope.path))
                expected = _expected(ctx, category, scope.path, task.paths)
                excluded = tuple(sorted(expected - set(checked)))
                verified = bool(checked) and not excluded
                reason = "Observed provider file inventory." if verified else "Expected scope files were not checked."
            elif category in ("tests", "property-testing"):
                paths = (
                    outcome.observed_property_paths if category == "property-testing" else outcome.observed_test_paths
                )
                checked = tuple(sorted(path for path in paths if scope_of(path, ctx.scopes) == scope.path))
                observed = bool(checked)
                if len(ctx.scopes) == 1:
                    observed = bool(outcome.observed_test_call or (result.test_counts and result.test_counts.executed))
                    if category == "property-testing":
                        observed = observed and task.require_property
                verified = executed and observed and _builtin(task)
                reason = (
                    "Observed executed tests in scope."
                    if verified
                    else "Scope-specific executed test evidence is unavailable."
                )
            elif task.id == "monorepo" and _builtin(task):
                verified = executed
                reason = "Workspace consistency check executed."
            result.coverage_evidence.append(
                CoverageEvidence(
                    result.provider,
                    category,
                    scope.path,
                    result.executed,
                    verified and executed,
                    checked,
                    excluded,
                    reason,
                )
            )
    result.commands = [c.args for c in outcome.commands]


def missing_coverage(
    ctx: RepositoryContext,
    config: Config,
    results: list[HealthResult],
    only: str | Collection[str] | None,
    changed: Collection[str] | None,
) -> list[str]:
    selected = {only} if isinstance(only, str) else set(only) if only is not None else None
    active = {e.category for result in results for e in result.coverage_evidence}
    if selected is not None:
        active |= selected
    active &= SCOPE_CATEGORIES
    narrow = changed if changed is not None and not expanded_by(changed) else None
    affected = scope_impact(ctx, narrow) if narrow is not None else None
    verified = {(e.category, e.scope) for result in results for e in result.coverage_evidence if e.verified}
    missing = []
    property_scopes = hypothesis_scopes(ctx) if "property-testing" in active else set()
    for scope in ctx.scopes:
        explicit = {
            c
            for c, mode in config.scope_modes.get(scope.path, {}).items()
            if mode == "required" and c in SCOPE_CATEGORIES
        }
        required = explicit | (
            {c for c in active if config.mode(c, scope.path) != "off"}
            if config.strict or config.verify_coverage
            else set()
        )
        for category in sorted(required):
            if selected is not None and category not in selected:
                continue
            if affected is not None:
                if category in ("tests", "property-testing") and scope.path not in affected:
                    continue
                if category in ("lint", "format") and not _expected(ctx, category, scope.path, narrow):
                    continue
            if (config.strict or config.verify_coverage) and category not in explicit:
                if category in FILE_CATEGORIES and not _expected(ctx, category, scope.path, narrow):
                    continue
                if category in ("tests", "property-testing") and not scope.has_tests:
                    continue
                if category == "property-testing" and (
                    scope.path not in property_scopes
                    or (selected is None and config.mode("tests", scope.path) == "off")
                ):
                    continue
            if (category, scope.path) not in verified:
                missing.append(f"{category}@{scope.path}")
    return missing


def missing_previous_files(
    entries: dict[str, dict[str, Any]], ctx: RepositoryContext, results: list[HealthResult]
) -> list[str]:
    """An excluded previously checked file must not be reported as fixed."""
    observed = {f.fingerprint for result in results for f in result.findings}
    missing = set()
    for fingerprint, entry in entries.items():
        file = entry.get("file")
        provider, category = entry.get("provider"), entry.get("category")
        if fingerprint in observed or not isinstance(file, str) or not ctx.has_file(file):
            continue
        if provider not in ("ruff", "ruff-format", "mypy"):
            continue
        if not any(
            e.provider == provider and e.files_checked is not None and file in e.files_checked
            for result in results
            for e in result.coverage_evidence
        ):
            missing.add(f"{category}@{scope_of(file, ctx.scopes)}")
    return sorted(missing)
