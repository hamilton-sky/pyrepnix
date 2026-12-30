"""Project-defined, opt-in platform checks."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

from pyrepnix.config.settings import Probe
from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome
from pyrepnix.providers.execution import _python
from pyrepnix.providers.imports import directory_error
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.runners.command import run_command


def plan_probe(probe: Probe, ctx: RepositoryContext) -> tuple[list[str], str | None, str | None]:
    command = list(probe.command)
    if command[0] == "{python}":
        command[0] = _python(ctx)
    system = platform.system().lower()
    if system == "darwin":
        system = "macos"
    if system not in probe.platforms:
        return command, f"runs on {', '.join(probe.platforms)} (current platform {system})", None
    error = directory_error(ctx.root, probe.cwd)
    exe = command[0]
    if "/" in exe or "\\" in exe:
        exe = str(ctx.root / probe.cwd / exe)
    if not error and not shutil.which(exe, path=probe.env.get("PATH")):
        error = f"Probe executable unavailable: {exe}"
    return command, None, error


def run_probe(probe: Probe, command: list[str], root: Path) -> Outcome:
    result = run_command(command, root / probe.cwd, probe.timeout, probe.env)
    outcome = Outcome(commands=[result])
    if result.spawn_error:
        outcome.error = f"Probe {probe.id} could not start: {result.spawn_error}"
    elif result.timed_out:
        outcome.error = f"Probe {probe.id} timed out after {probe.timeout}s."
    elif result.exit_code:
        outcome.findings.append(
            Finding(
                f"probe/{probe.id}",
                "tests",
                "probe-failed",
                "error",
                f"Probe {probe.id} failed (exit {result.exit_code}).\n{result.output.strip()[-2000:]}",
                metadata={"reproduce": ["pyrepnix", "check", "tests", f"--probes={probe.id}"]},
            )
        )
    return outcome
