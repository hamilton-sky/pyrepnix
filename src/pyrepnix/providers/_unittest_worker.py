"""Run unittest discovery in the target interpreter with a structured result report."""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path
from unittest import TestCase, TextTestResult, TextTestRunner, main


class CountingResult(TextTestResult):
    def startTestRun(self) -> None:
        super().startTestRun()
        self.tally: Counter[str] = Counter()
        self._reported: Counter[str] = Counter()

    def _pending(self) -> Counter[str]:
        # unittest's result lists are cumulative, including outcomes of subtests.
        # Observe the new entries once per test invocation, even for a repeated
        # TestCase object in a custom suite.
        reported = Counter(
            failed=len(self.failures) + len(self.unexpectedSuccesses),
            errored=len(self.errors),
            skipped=len(self.skipped),
        )
        pending = reported - self._reported
        self._reported = reported
        return pending

    def startTest(self, test: TestCase) -> None:
        # Class/module fixture failures and skips can occur outside a test.
        self.tally.update(self._pending())
        super().startTest(test)

    def stopTest(self, test: TestCase) -> None:
        pending = self._pending()
        outcome = next((kind for kind in ("errored", "failed", "skipped") if pending[kind]), "passed")
        # Expected failures ran and are considered successful. Multiple subtest
        # outcomes are folded into the single invocation by severity.
        self.tally[outcome] += 1
        super().stopTest(test)

    def stopTestRun(self) -> None:
        self.tally.update(self._pending())
        super().stopTestRun()

    def counts(self) -> dict[str, int]:
        return {
            "collected": sum(self.tally.values()),
            "passed": self.tally["passed"],
            "failed": self.tally["failed"],
            "errored": self.tally["errored"],
            "skipped": self.tally["skipped"],
        }


class CountingRunner(TextTestRunner):
    # TextTestRunner supplies the wrapped stream expected by TextTestResult.
    resultclass = CountingResult  # type: ignore[assignment]


def run() -> int:
    report, *args = sys.argv[1:]
    # Match the import path of `python -m unittest`, rather than making the
    # directory containing this pyrepnix worker importable by project tests.
    sys.path[0] = os.getcwd()
    sys.argv = ["python -m unittest", "discover", *args]
    program = main(module=None, exit=False, testRunner=CountingRunner)
    result = program.result
    assert isinstance(result, CountingResult)
    evidence = result.counts()
    Path(report).write_text(json.dumps(evidence), encoding="utf-8")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(run())
