"""`pyrepnix fix`: run the fixers of the active providers, then re-check what they touched."""

from __future__ import annotations

from dataclasses import dataclass, field

from pyrepnix.check import HealthRun, run_check
from pyrepnix.config.settings import Config
from pyrepnix.providers.base import Provider, detect, resolve_command
from pyrepnix.providers.catalog import PROVIDERS_BY_ID
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.runners.command import run_command

FIX_ORDER = ("ruff", "isort", "ruff-format", "black", "codespell")


@dataclass
class FixerResult:
    provider: Provider
    ok: bool
    message: str


@dataclass
class FixRun:
    fixers: list[FixerResult] = field(default_factory=list)
    check: HealthRun | None = None

    @property
    def failed(self) -> bool:
        return any(not f.ok for f in self.fixers)

    @property
    def exit_code(self) -> int:
        if self.failed:
            return 2
        return self.check.exit_code if self.check is not None else 0


def _run_fixer(provider: Provider, ctx: RepositoryContext, timeout: float) -> FixerResult:
    command = resolve_command(provider, ctx)
    if command is None:
        return FixerResult(provider, False, f"{provider.name}: its `{provider.binary}` command was not found.")
    args = [*provider.fixer, *(provider.fix_targets(ctx) if provider.fix_targets else [])]
    result = run_command([*command, *args], ctx.root, timeout)
    if result.spawn_error:
        return FixerResult(provider, False, f"{provider.name}: could not start: {result.spawn_error}")
    if result.timed_out:
        return FixerResult(provider, False, f"{provider.name}: timed out after {timeout:g}s.")
    if result.exit_code not in provider.fixer_ok:
        detail = (result.output.strip().splitlines() or [""])[-1]
        return FixerResult(provider, False, f"{provider.name}: failed (exit {result.exit_code}). {detail}".rstrip())
    return FixerResult(provider, True, f"{provider.name}: ran `{' '.join(args)}`.")


def run_fix(ctx: RepositoryContext, config: Config, category: str | None = None, check: bool = True) -> FixRun:
    providers = [
        provider
        for provider in (PROVIDERS_BY_ID[i] for i in FIX_ORDER)
        if provider.fixer
        and detect(provider, ctx, config).active
        and config.mode(provider.category) != "off"
        and (category is None or category in provider.categories)
    ]
    run = FixRun()
    timeout = float(config.timeout_seconds)
    for provider in providers:
        run.fixers.append(_run_fixer(provider, ctx, timeout))
    if check and providers:
        run.check = run_check(ctx, config, only={p.category for p in providers})
    return run
