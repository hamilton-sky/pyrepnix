"""Project-defined test commands, scripts and structured execution evidence."""

from __future__ import annotations

import shutil
import time

from pyrepnix.config.settings import Config
from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Outcome, RunInput
from pyrepnix.providers.execution import TESTS_TIMEOUT_KEY
from pyrepnix.providers.reports import read_counts, report_stamp
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.runners.command import run_command

TEST_SCRIPTS = (
    "tests/run.sh",
    "tests/run_tests.sh",
    "tests/run-tests.sh",
    "scripts/test.sh",
    "scripts/tests.sh",
    "scripts/run_tests.sh",
    "scripts/run-tests.sh",
    "run_tests.sh",
    "run-tests.sh",
    "test.sh",
)


def test_script(ctx: RepositoryContext) -> str | None:
    """The project's own test runner script, when it has one at a conventional path."""
    return next((rel for rel in TEST_SCRIPTS if ctx.has_file(rel)), None)


def test_command(ctx: RepositoryContext, config: Config) -> list[str] | None:
    """What `test-command` runs: `[tool.pyrepnix.tests] command`, else the runner script under bash."""
    if config.test_command:
        return list(config.test_command)
    script = test_script(ctx)
    if script is None:
        return None
    return [shutil.which("bash") or shutil.which("sh") or "/bin/sh", script]


def _test_command(inp: RunInput) -> Outcome:
    argv = test_command(inp.ctx, inp.config)
    if argv is None:
        return Outcome(error="No test command: set [tool.pyrepnix.tests] command.")
    report = inp.ctx.root / inp.config.test_report if inp.config.test_report else None
    try:
        before = report_stamp(inp.ctx.root, report) if report else None
    except (OSError, ValueError, RuntimeError) as error:
        return Outcome(error=f"Invalid test report path {report}: {error}")
    started = time.time_ns()
    result = run_command(argv, inp.ctx.root, inp.timeout)
    label = " ".join(argv)
    if result.spawn_error:
        return Outcome(error=f"`{label}` could not start: {result.spawn_error}", commands=[result])
    if result.timed_out:
        seconds = int(result.duration_ms / 1000)
        return Outcome(
            error=f"`{label}` timed out after {seconds}s. Raise {TESTS_TIMEOUT_KEY} if this is expected.",
            commands=[result],
        )
    outcome = Outcome(commands=[result])
    if result.exit_code != 0:
        outcome.findings = n.generic_failure(
            "test-command", "tests", result.output, f"`{label}` failed (exit {result.exit_code})."
        )
        outcome.findings[0].metadata["command"] = label
    if report is None:
        if result.exit_code == 0:
            outcome.message = "command passed, test count unknown"
        return outcome

    try:
        after = report_stamp(inp.ctx.root, report)
        if after is None:
            raise ValueError("missing report")
        # Allow coarse filesystem timestamp resolution, but never reuse an unchanged file.
        if after == before or after[2] < started - 1_000_000_000:
            raise ValueError("stale report")
        counts = read_counts(report)
        if report_stamp(inp.ctx.root, report) != after:
            raise ValueError("report changed while reading")
    except (OSError, ValueError, RuntimeError) as error:
        outcome.error = f"Incomplete test run ({inp.config.test_report}): {error}."
        return outcome
    outcome.test_counts = counts
    if counts.executed < inp.config.min_executed:
        outcome.error = f"Incomplete test run: executed {counts.executed}, required at least {inp.config.min_executed}."
    if (counts.failed or counts.errored) and not outcome.findings:
        outcome.findings = n.generic_failure("test-command", "tests", "", f"Test report: {counts.summary()}.")
    return outcome
