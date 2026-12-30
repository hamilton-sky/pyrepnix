"""Preview and apply setup plans across explicitly named local repositories."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

from pyrepnix.config.settings import Config, ConfigError, load_config
from pyrepnix.reporting.diagnostics import print_diagnostic
from pyrepnix.repository.detect import RepositoryContext, detect_repository
from pyrepnix.setup import SetupError, SetupPlan, apply_plan, build_plan, prepare_plan


def _target_plan(root: Path, select: list[str] | None) -> tuple[RepositoryContext, Config, SetupPlan]:
    if not root.is_dir():
        raise SetupError("not a directory")
    ctx = detect_repository(root)
    if not ctx.is_python:
        raise SetupError("no Python project found here")
    config = load_config(root, ctx.pyproject, [s.path for s in ctx.scopes])
    return ctx, config, build_plan(ctx, config, select)


def run_sync(
    roots: list[Path],
    *,
    select: list[str] | None,
    dry_run: bool,
    ci: bool,
    yes: bool,
    render: Callable[[SetupPlan], str],
) -> int:
    """Preflight every repository and ask once before applying independent setup plans."""
    if not roots:
        print_diagnostic("pyrepnix: sync requires explicit repository directories.", file=sys.stderr)
        return 2
    plans: list[tuple[RepositoryContext, Config, SetupPlan]] = []
    seen: set[Path] = set()
    for requested in roots:
        try:
            root = requested.resolve()
            if root in seen or any(root in other.parents or other in root.parents for other in seen):
                raise SetupError("duplicate or overlapping repository directory")
            seen.add(root)
            ctx, config, plan = _target_plan(root, select)
            prepare_plan(ctx, plan, require_installer=not (ci or dry_run))
        except (ConfigError, SetupError, OSError, ValueError, TypeError, AttributeError, RuntimeError) as error:
            print_diagnostic(
                f"pyrepnix: {requested}: {error}. Sync refused before applying any changes.", file=sys.stderr
            )
            return 2
        plans.append((ctx, config, plan))

    pending = 0
    for ctx, _, plan in plans:
        print_diagnostic(f"Repository: {ctx.root}")
        print_diagnostic(render(plan))
        if plan.has_pending_steps:
            pending += 1
    print_diagnostic(f"Sync: {pending} of {len(plans)} repositories have pending setup steps.")
    if ci:
        return int(bool(pending))
    if dry_run or not pending:
        return 0
    if not yes:
        if not sys.stdin.isatty():
            print_diagnostic(
                "pyrepnix: pass --yes to sync without a terminal, or --dry-run to preview.", file=sys.stderr
            )
            return 2
        try:
            answer = input("Apply these plans? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            print_diagnostic()
            return 1
        if answer.strip().lower() not in ("y", "yes"):
            return 1

    # Recompute every plan after the aggregate confirmation. If any preview is stale,
    # stop before the first write.
    for ctx, config, plan in plans:
        try:
            fresh_ctx, fresh_config, fresh_plan = _target_plan(ctx.root, select)
            if fresh_config != config or fresh_plan != plan:
                raise SetupError("repository changed since the preview; run sync again")
            prepare_plan(fresh_ctx, fresh_plan)
        except (ConfigError, SetupError, OSError, ValueError, TypeError, AttributeError, RuntimeError) as error:
            print_diagnostic(
                f"pyrepnix: {ctx.root}: {error}. Sync refused before applying any changes.", file=sys.stderr
            )
            return 2

    for ctx, config, plan in plans:
        print_diagnostic(f"Applying setup to {ctx.root}")
        code = apply_plan(ctx, config, plan, yes=True, render=render)
        if code:
            print_diagnostic(f"pyrepnix: sync stopped at {ctx.root}; review the results above.", file=sys.stderr)
            return code
    return 0
