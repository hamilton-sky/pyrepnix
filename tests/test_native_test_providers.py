"""Native provider evidence is structured and produced by the actual test runner."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from pyrepnix.config.settings import Config
from pyrepnix.core.models import TestCounts as Counts
from pyrepnix.providers.base import RunInput
from pyrepnix.providers.catalog import PROVIDERS_BY_ID
from pyrepnix.repository.detect import detect_repository


def run_provider(repo, tmp_path: Path, provider: str, command: list[str] | None = None):
    reports = tmp_path / "reports"
    reports.mkdir(exist_ok=True)
    runner = PROVIDERS_BY_ID[provider].run
    assert runner is not None
    return runner(RunInput(detect_repository(repo.root), Config(), command or [], 30, reports))


def unittest_discovery(repo, code: str):
    repo.write("tests/test_demo.py", code)
    repo.write(".github/workflows/ci.yml", "steps:\n  - run: python -m unittest discover -s tests\n")


@pytest.mark.parametrize(
    ("code", "evidence"),
    [
        ("import unittest\n", Counts(0, 0, 0, 0, 0)),
        (
            """
            import unittest

            class Suite(unittest.TestCase):
                @unittest.skip("not here")
                def test_skip(self):
                    pass
            """,
            Counts(1, 0, 0, 0, 1),
        ),
        (
            """
            import unittest

            class Suite(unittest.TestCase):
                @unittest.skip("not here")
                def test_case(self):
                    pass
            """,
            Counts(1, 0, 0, 0, 1),
        ),
        (
            """
            import unittest

            class Suite(unittest.TestCase):
                @unittest.skip("not here")
                def test_skip(self):
                    pass

            def load_tests(loader, tests, pattern):
                case = Suite("test_skip")
                return unittest.TestSuite([case, case])
            """,
            Counts(2, 0, 0, 0, 2),
        ),
    ],
)
def test_unittest_empty_and_skipped_are_incomplete(repo, tmp_path, code, evidence):
    unittest_discovery(repo, code)
    outcome = run_provider(repo, tmp_path, "unittest")
    assert outcome.test_counts == evidence
    assert outcome.error and "executed no tests" in outcome.error


def test_unittest_mixed_results_include_subtests_once(repo, tmp_path):
    unittest_discovery(
        repo,
        """
        import unittest

        class Suite(unittest.TestCase):
            def test_pass(self):
                pass

            @unittest.skip("not here")
            def test_skip(self):
                pass

            def test_error(self):
                raise ValueError("boom")

            def test_failure(self):
                for index in range(2):
                    with self.subTest(index=index):
                        self.assertEqual(index, -1)
        """,
    )
    outcome = run_provider(repo, tmp_path, "unittest")
    assert outcome.test_counts == Counts(4, 1, 1, 1, 1)
    assert outcome.error is None and outcome.findings


def test_unittest_counts_failure_of_test_case_method(repo, tmp_path):
    unittest_discovery(
        repo,
        """
        import unittest

        class Suite(unittest.TestCase):
            def test_case(self):
                self.fail("boom")
        """,
    )
    outcome = run_provider(repo, tmp_path, "unittest")
    assert outcome.test_counts == Counts(1, 0, 1, 0, 0)
    assert outcome.error is None and outcome.findings


def test_unittest_counts_fixture_failures_and_skips(repo, tmp_path):
    unittest_discovery(
        repo,
        """
        import unittest

        class ErrorInSetup(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                raise RuntimeError("fixture failed")

            def test_case(self):
                pass

        class SkipInSetup(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                raise unittest.SkipTest("not here")

            def test_case(self):
                pass

        class ErrorInTeardown(unittest.TestCase):
            def test_case(self):
                pass

            @classmethod
            def tearDownClass(cls):
                raise RuntimeError("fixture failed")
        """,
    )
    outcome = run_provider(repo, tmp_path, "unittest")
    assert outcome.test_counts == Counts(4, 1, 0, 2, 1)
    assert outcome.error is None and outcome.findings


def test_unittest_aggregates_multiple_discovery_suites(repo, tmp_path):
    code = """
    import unittest

    class Suite(unittest.TestCase):
        def test_case(self):
            pass
    """
    repo.write("one/test_one.py", code)
    repo.write("two/test_two.py", code)
    repo.write(
        ".github/workflows/ci.yml",
        "steps:\n  - run: python -m unittest discover -s one\n  - run: python -m unittest discover -s two\n",
    )
    outcome = run_provider(repo, tmp_path, "unittest")
    assert outcome.test_counts == Counts(2, 2, 0, 0, 0)
    assert outcome.error is None and len(outcome.commands) == 2
    repo.write("one/test_one.py", "import unittest\n")
    outcome = run_provider(repo, tmp_path, "unittest")
    assert outcome.test_counts == Counts(1, 1, 0, 0, 0)
    assert outcome.error and "executed no tests" in outcome.error


def test_unittest_expected_failure_still_executes(repo, tmp_path):
    unittest_discovery(
        repo,
        """
        import unittest

        class Suite(unittest.TestCase):
            @unittest.expectedFailure
            def test_case(self):
                self.assertTrue(False)
        """,
    )
    outcome = run_provider(repo, tmp_path, "unittest")
    assert outcome.test_counts == Counts(1, 1, 0, 0, 0)
    assert outcome.error is None


def test_pytest_report_surfaces_all_skipped(repo, tmp_path):
    repo.write(
        "tests/test_demo.py",
        """
        import pytest

        @pytest.mark.skip(reason="not here")
        def test_case():
            pass
        """,
    )
    outcome = run_provider(repo, tmp_path, "pytest", [sys.executable, "-m", "pytest"])
    assert outcome.test_counts == Counts(1, 0, 0, 0, 1)
    assert outcome.error is None


@pytest.mark.parametrize(
    "report",
    [
        "<not-xml",
        '<testsuite tests="1"><testcase><failure/></testcase></testsuite>',
    ],
)
def test_pytest_invalid_or_contradictory_report_is_incomplete(repo, tmp_path, report):
    runner = repo.write(
        "fake_pytest.py",
        f"""
        import sys
        from pathlib import Path

        report = next(arg.split("=", 1)[1] for arg in sys.argv[1:] if arg.startswith("--junitxml="))
        Path(report).write_text({report!r}, encoding="utf-8")
        """,
    )
    outcome = run_provider(repo, tmp_path, "pytest", [sys.executable, str(runner)])
    assert outcome.error and "Incomplete pytest run" in outcome.error
