"""Shared command execution and report handling for providers."""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, RunInput
from pyrepnix.providers.normalizers import generic_failure
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.runners.command import CommandResult, run_command

Parser = Callable[[str, str], list[Finding]]


def _exec(inp: RunInput, extra: list[str]) -> CommandResult:
    if inp.force_fresh:
        extra = [*extra, "--no-cache"]
    return run_command([*inp.command, *extra], inp.cwd, inp.timeout)


TESTS_TIMEOUT_KEY = "[tool.pyrepnix.tests] timeout-seconds"


def _failed_to_run(result: CommandResult, name: str, knob: str = "execution.timeout-seconds") -> str | None:
    if result.spawn_error:
        return f"{name} could not start: {result.spawn_error}"
    if result.timed_out:
        seconds = int(result.duration_ms / 1000)
        return f"{name} timed out after {seconds}s. Raise {knob} if this is expected."
    return None


def simple(
    name: str,
    args: Callable[[RepositoryContext], list[str]],
    parse: Parser,
    *,
    finding_codes: tuple[int, ...] = (1,),
    stream: str = "stdout",
    changed_args: Callable[[RepositoryContext, list[str]], list[str]] | None = None,
) -> Callable[[RunInput], Outcome]:
    """A runner for tools that print their findings and exit non-zero when there are any.

    `changed_args` builds the arguments for explicit files when the run has `inp.paths`.
    """

    def runner(inp: RunInput) -> Outcome:
        if inp.paths is not None and changed_args is not None:
            result = _exec(inp, changed_args(inp.ctx, inp.paths))
        else:
            result = _exec(inp, args(inp.ctx))
        error = _failed_to_run(result, name)
        if error:
            return Outcome(error=error, commands=[result])
        text = {"stdout": result.stdout, "stderr": result.stderr}.get(stream, result.output)
        if result.exit_code == 0 or result.exit_code in finding_codes:
            # Tools such as Ruff use --exit-zero. Their report is the only signal of findings.
            try:
                findings = parse(text, str(inp.ctx.root))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                return Outcome(error=f"{name} output could not be read ({exc}).", commands=[result])
            if findings or result.exit_code == 0:
                return Outcome(findings=findings, commands=[result])
            return Outcome(
                findings=generic_failure(name.lower(), "lint", result.output, f"{name} reported problems."),
                commands=[result],
            )
        return Outcome(error=f"{name} exited with code {result.exit_code}.\n{result.output[-2000:]}", commands=[result])

    return runner


def _with_report_file(
    name: str, build: Callable[[RunInput, Path], list[str]], parse: Parser
) -> Callable[[RunInput], Outcome]:
    """For tools that write their JSON report to a file instead of stdout."""

    def runner(inp: RunInput) -> Outcome:
        report = inp.tmp / f"{name.lower()}-report.json"
        result = _exec(inp, build(inp, report))
        error = _failed_to_run(result, name)
        if error:
            return Outcome(error=error, commands=[result])
        if result.exit_code not in (0, 1):
            return Outcome(
                error=f"{name} exited with code {result.exit_code}.\n{result.output[-2000:]}", commands=[result]
            )
        text = report.read_text(encoding="utf-8") if report.is_file() else "[]"
        try:
            findings = parse(text, str(inp.ctx.root))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return Outcome(error=f"{name} report could not be read ({exc}).", commands=[result])
        if result.exit_code == 1 and not findings:
            return Outcome(error=f"{name} exited with code 1 but produced no usable report.", commands=[result])
        return Outcome(findings=findings, commands=[result])

    return runner


def _python(ctx: RepositoryContext) -> str:
    for name in ("python", "python3"):
        if ctx.venv_bin is not None:
            for candidate in (name, f"{name}.exe"):
                if (ctx.venv_bin / candidate).is_file():
                    return str(ctx.venv_bin / candidate)
    return shutil.which("python3") or shutil.which("python") or sys.executable
