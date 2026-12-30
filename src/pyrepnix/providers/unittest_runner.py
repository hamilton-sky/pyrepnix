"""Standard-library unittest detection and discovery."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from pyrepnix.core.models import TestCounts
from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Outcome, RunInput, usage_text
from pyrepnix.providers.execution import TESTS_TIMEOUT_KEY, _failed_to_run, _python
from pyrepnix.providers.reports import read_counts
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.runners.command import run_command

UNITTEST_INVOCATION = re.compile(r"-m\s+unittest\b(?P<args>[^\n;&|)]*)")


def _uses_pytest(ctx: RepositoryContext) -> bool:
    return (
        ctx.declares("pytest")
        or "pytest" in ctx.tool
        or ctx.has_file("pytest.ini")
        or ctx.setup_cfg.has_section("tool:pytest")
        or ctx.tox_ini.has_section("pytest")
        or bool(re.search(r"\bpytest\b", usage_text(ctx)))
    )


def _imports_unittest(ctx: RepositoryContext, cfg: object = None) -> bool:
    for rel in ctx.test_files[:50]:
        try:
            head = (ctx.root / rel).read_text(encoding="utf-8", errors="replace")[:4000]
        except OSError:
            continue
        if re.search(r"^\s*(import unittest|from unittest\b)", head, re.MULTILINE):
            return True
    return False


def unittest_suites(ctx: RepositoryContext) -> list[list[str]]:
    """The `discover` arguments the project's automation uses, e.g. `-s tests/py`; one run per start dir."""
    suites: list[list[str]] = []
    for match in UNITTEST_INVOCATION.finditer(usage_text(ctx)):
        try:
            words = shlex.split(match.group("args"))
        except ValueError:
            words = match.group("args").split()
        if not words or words[0] != "discover":
            continue
        start, top, i = None, None, 1
        while i < len(words):
            word = words[i]
            if word in ("-s", "--start-directory", "-t", "--top-level-directory") and i + 1 < len(words):
                if word in ("-s", "--start-directory"):
                    start = words[i + 1]
                else:
                    top = words[i + 1]
                i += 2
                continue
            if word in ("-p", "--pattern", "-k") and i + 1 < len(words):
                i += 2  # a pattern narrows the run to some tests; pyrepnix runs them all
                continue
            if not word.startswith("-") and start is None:
                start = word
            i += 1
        if start is None or not (ctx.root / start).is_dir():
            continue
        args = ["-s", start, *(["-t", top] if top else [])]
        if args not in suites:
            suites.append(args)
    return suites or [[]]


def _unittest(inp: RunInput) -> Outcome:
    outcome = Outcome()
    counts: list[TestCounts] = []
    worker = Path(__file__).with_name("_unittest_worker.py")
    for index, suite in enumerate(unittest_suites(inp.ctx)):
        report = inp.tmp / f"unittest-{index}.json"
        result = run_command([_python(inp.ctx), str(worker), str(report), *suite], inp.ctx.root, inp.timeout)
        outcome.commands.append(result)
        error = _failed_to_run(result, "unittest", TESTS_TIMEOUT_KEY)
        if error:
            if result.timed_out:
                error += " If the project runs its tests another way, set [tool.pyrepnix.tests] command instead."
            outcome.error = error
            return outcome
        if result.exit_code not in (0, 1):
            outcome.error = f"unittest exited with code {result.exit_code}.\n{result.output[-2000:]}"
            return outcome
        if result.exit_code == 1:
            outcome.findings.extend(
                n.unittest(result.stderr, str(inp.ctx.root))
                or n.generic_failure("unittest", "tests", result.output, "unittest reported failures.")
            )
        try:
            evidence = read_counts(report)
        except (OSError, ValueError, RecursionError) as error:
            outcome.error = f"Incomplete unittest run ({error})."
            return outcome
        counts.append(evidence)
        if not evidence.executed:
            outcome.error = f"unittest executed no tests ({' '.join(suite) or 'from the repository root'})."
    outcome.test_counts = TestCounts(
        sum(c.collected for c in counts),
        sum(c.passed for c in counts),
        sum(c.failed for c in counts),
        sum(c.errored for c in counts),
        sum(c.skipped for c in counts),
    )
    return outcome
