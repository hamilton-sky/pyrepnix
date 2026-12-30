"""Stable, typed entry points for repository health reports."""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import Any

from pyrepnix.audit import run_audit, scope_report
from pyrepnix.check import run_check
from pyrepnix.config.baseline import BaselineError
from pyrepnix.config.settings import Config, ConfigError, load_config
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.redaction import redact_text
from pyrepnix.planning import plan_tasks
from pyrepnix.plugins import load_plugins
from pyrepnix.preview import preview
from pyrepnix.reporting.reporters import render_json
from pyrepnix.repository.changes import ChangedFilesError, changed_files
from pyrepnix.repository.detect import RepositoryContext, detect_repository

__all__ = ["APIError", "Report", "audit", "check", "plan"]


class APIError(Exception):
    """Invalid input, configuration, or repository access; equivalent to CLI exit 2."""

    exit_code = 2

    def __init__(self, message: str) -> None:
        super().__init__(redact_text(message))


@dataclass(frozen=True)
class Report:
    """CLI-compatible, JSON-safe report payload and exit status."""

    exit_code: int
    report: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        """Return the report payload, with the same fields as CLI JSON."""
        return self.report


def _report(exit_code: int, data: dict[str, Any]) -> Report:
    # Share the CLI's serialization and redaction boundary, including nested plugin diagnostics.
    payload = json.loads(render_json(data))
    return Report(exit_code, payload)


def _load(path: str | PathLike[str], plugins: Collection[str], *, checking: bool) -> tuple[RepositoryContext, Config]:
    root = Path(path).resolve()
    if not root.is_dir():
        raise APIError(f"{root} is not a directory")
    ctx = detect_repository(root)
    for diagnostic in ctx.diagnostics:
        if diagnostic.startswith("pyproject.toml invalid metadata") or (
            checking and diagnostic.startswith("pyproject.toml")
        ):
            raise ConfigError(diagnostic)
    config = load_config(root, ctx.pyproject, [scope.path for scope in ctx.scopes])
    if plugins:
        config.plugins = load_plugins(plugins, config)
    if checking and not ctx.is_python:
        raise APIError("No Python project found here (no pyproject.toml, setup.py, or .py files).")
    return ctx, config


def audit(
    path: str | PathLike[str] = ".",
    *,
    plugins: Collection[str] = (),
    scopes: bool = False,
) -> Report:
    """Inventory repository coverage using the same detection as CLI audit."""
    try:
        ctx, config = _load(path, plugins, checking=False)
        if scopes:
            data = scope_report(ctx, config)
            return _report(2 if data["missingRequired"] else 0, data)
        inventory = run_audit(ctx, config)
        return _report(2 if inventory.missing_required else 0, inventory.to_dict())
    except (ConfigError, OSError, ValueError, RuntimeError) as error:
        raise APIError(str(error)) from None


def _selection(
    ctx: RepositoryContext,
    config: Config,
    category: str | None,
    strict: bool,
    changed: bool,
    base: str | None,
) -> list[str] | None:
    if category is not None and category not in CATEGORY_IDS:
        raise APIError(f"Unknown category: {category}")
    config.strict |= strict
    config.workspace_enabled |= category == "monorepo"
    config.coverage_base = base or None
    return changed_files(ctx.root, base or None, float(config.timeout_seconds)) if changed or base is not None else None


def check(
    path: str | PathLike[str] = ".",
    *,
    category: str | None = None,
    plugins: Collection[str] = (),
    strict: bool = False,
    use_baseline: bool = True,
    changed: bool = False,
    base: str | None = None,
    only_new: bool = False,
) -> Report:
    """Execute active checks in a trusted repository and return a redacted report."""
    try:
        ctx, config = _load(path, plugins, checking=True)
        paths = _selection(ctx, config, category, strict, changed, base)
        run = run_check(ctx, config, only=category, use_baseline=use_baseline, changed=paths, base=base or None)
        return _report(run.exit_code, run.to_dict(only_new=only_new))
    except (ConfigError, BaselineError, ChangedFilesError, OSError, ValueError, RuntimeError) as error:
        raise APIError(str(error)) from None


def plan(
    path: str | PathLike[str] = ".",
    *,
    category: str | None = None,
    plugins: Collection[str] = (),
    strict: bool = False,
    changed: bool = False,
    base: str | None = None,
    history: str | PathLike[str] | None = None,
) -> Report:
    """Preview check tasks and dependency blockers without executing providers."""
    try:
        ctx, config = _load(path, plugins, checking=True)
        paths = _selection(ctx, config, category, strict, changed, base)
        tasks, missing = plan_tasks(ctx, config, category, paths, preview=True)
        data = preview(tasks, missing, paths, Path(history) if history is not None else None)
        blocked = any(row.get("blockedReason") for row in data["tasks"])
        incomplete = missing or blocked or any(task.unavailable and not task.skip for task in tasks)
        return _report(2 if incomplete else 0, data)
    except (ConfigError, ChangedFilesError, OSError, ValueError, RuntimeError) as error:
        raise APIError(str(error)) from None
