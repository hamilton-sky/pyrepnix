"""Gaps found by running pyrepnix 0.1.0 on real repositories (codeintel and feature-flow)."""

from __future__ import annotations

import json
import stat
import sys

from pyrepnix.cli import main
from pyrepnix.providers.normalizers import unittest as parse_unittest
from pyrepnix.providers.targets import ruff_targets
from pyrepnix.repository.detect import detect_repository


def run(repo, capsys, *args: str) -> tuple[int, str]:
    code = main(["--no-color", "-C", str(repo.root), *args])
    return code, capsys.readouterr().out


# --- Ruff lints what the project lints ----------------------------------------------------------


def test_ruff_follows_the_paths_ci_lints(repo) -> None:
    repo.write("plans/scratch.py", "import os\n")
    repo.write(".github/workflows/ci.yml", "jobs:\n  lint:\n    steps:\n      - run: ruff check src tests\n")
    assert ruff_targets(detect_repository(repo.root)) == ["src", "tests"]


def test_ruff_lints_everything_when_any_invocation_does(repo) -> None:
    repo.write(".github/workflows/ci.yml", "steps:\n  - run: ruff check src\n  - run: ruff check .\n")
    assert ruff_targets(detect_repository(repo.root)) == ["."]
    repo.write(".github/workflows/ci.yml", "steps:\n  - run: ruff check src\n")
    repo.write(".pre-commit-config.yaml", "repos:\n  - hooks:\n      - id: ruff\n")
    assert ruff_targets(detect_repository(repo.root)) == ["."]


def test_ruff_ignores_words_that_are_not_paths(repo) -> None:
    repo.write("Makefile", "lint:\n\truff check --output-format github $(SRC) nothing-here\n")
    assert ruff_targets(detect_repository(repo.root)) == ["."]


def test_ruff_check_and_fix_get_the_paths(repo, capsys) -> None:
    repo.write(".github/workflows/ci.yml", "steps:\n  - run: ruff check src\n")
    log = repo.root / "ruff.log"
    _logging_tool(repo, "ruff", log, "[]")
    assert run(repo, capsys, "check", "lint")[0] == 0
    assert run(repo, capsys, "fix", "lint")[0] == 0
    calls = log.read_text().splitlines()
    assert calls[0].endswith("--exit-zero src")
    assert calls[1] == "check --fix src"


# --- unittest suites ----------------------------------------------------------------------------

UNITTEST_STDERR = """\
.F.E
======================================================================
ERROR: test_boom (tests.py.test_mod.Things.test_boom)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/r/tests/py/test_mod.py", line 9, in test_boom
    helper()
  File "/usr/lib/python3.13/json/__init__.py", line 3, in helper
    raise KeyError("x")
KeyError: 'x'

======================================================================
FAIL: test_sum (tests.py.test_mod.Things)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "/r/tests/py/test_mod.py", line 6, in test_sum
    self.assertEqual(1 + 1, 3)
AssertionError: 2 != 3

----------------------------------------------------------------------
Ran 4 tests in 0.001s

FAILED (failures=1, errors=1)
"""


def test_unittest_output_is_parsed() -> None:
    error, failure = parse_unittest(UNITTEST_STDERR, "/r")
    assert error.type == "test-error" and failure.type == "test-failure"
    assert error.message == "tests.py.test_mod.Things.test_boom: KeyError: 'x'"
    assert (error.file, error.line) == ("tests/py/test_mod.py", 9)  # not the library frame
    assert failure.message == "tests.py.test_mod.Things.test_sum: AssertionError: 2 != 3"


def _unittest_repo(repo, ci: str | None) -> None:
    repo.write(
        "pyproject.toml",
        """
        [build-system]
        requires = ["setuptools>=77"]
        build-backend = "setuptools.build_meta"

        [project]
        name = "demo"
        version = "1.0.0"
        description = "Demo"
        license = "MIT"
        """,
    )
    repo.write(
        "tests/py/test_mod.py",
        """
        import unittest


        class Things(unittest.TestCase):
            def test_ok(self):
                self.assertTrue(True)

            def test_sum(self):
                self.assertEqual(1 + 1, 3)
        """,
    )
    (repo.root / "tests" / "test_demo.py").unlink()
    if ci:
        repo.write(".github/workflows/ci.yml", f"steps:\n  - run: {ci}\n")


def test_a_unittest_suite_counts_as_tests_and_runs(repo, capsys) -> None:
    _unittest_repo(repo, 'python -m unittest discover -s tests/py -p "test_m*.py"')
    code, out = run(repo, capsys, "audit", "--format", "json")
    tests = {c["category"]: c for c in json.loads(out)["categories"]}["tests"]
    assert tests["coverage"] == "covered"
    assert [p["id"] for p in tests["providers"] if p["state"] == "active"] == ["unittest"]

    code, out = run(repo, capsys, "check", "tests", "--format", "json")
    assert code == 1, out
    (result,) = json.loads(out)["results"]
    assert result["provider"] == "unittest"
    assert [f["message"] for f in result["findings"]] == ["test_mod.Things.test_sum: AssertionError: 2 != 3"]


def test_unittest_imports_are_enough_without_ci(repo, capsys) -> None:
    _unittest_repo(repo, None)
    (repo.root / "tests" / "py" / "__init__.py").write_text("")
    (repo.root / "tests" / "__init__.py").write_text("")
    _, out = run(repo, capsys, "check", "tests", "--format", "json")
    (result,) = json.loads(out)["results"]
    assert result["provider"] == "unittest" and result["status"] == "fail"


def test_unittest_stays_out_of_the_way_of_pytest(repo, capsys) -> None:
    repo.write("tests/test_unit.py", "import unittest\n")
    _, out = run(repo, capsys, "audit", "--format", "json")
    tests = {c["category"]: c for c in json.loads(out)["categories"]}["tests"]
    assert "unittest" not in [p["id"] for p in tests["providers"] if p["state"] == "active"]


# --- pytest and coverage share one run ----------------------------------------------------------


def _logging_tool(
    repo, name: str, log, stdout: str, exit_code: int = 0, report: str | None = None, report_exit: int = 0
) -> None:
    script = repo.root / ".venv" / "bin" / name
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"open({str(log)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        f"out = {report!r} if sys.argv[1:2] == ['report'] and {report!r} is not None else {stdout!r}\n"
        "sys.stdout.write(out)\n"
        f"sys.exit({report_exit} if sys.argv[1:2] == ['report'] else {exit_code})\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


def test_coverage_honors_native_threshold_outside_pyproject(repo, capsys) -> None:
    repo.write("setup.cfg", "[coverage:report]\nfail_under = 95\n")
    _logging_tool(repo, "coverage", repo.root / "calls.log", "", report="75\n", report_exit=2)
    code, out = run(repo, capsys, "check", "coverage", "--format", "json")
    assert code == 1
    [finding] = json.loads(out)["results"][0]["findings"]
    assert finding["rule_id"] == "coverage/threshold" and "75.0%" in finding["message"]


def test_pytest_and_coverage_run_the_suite_once(repo, capsys) -> None:
    repo.write(
        "pyproject.toml", (repo.root / "pyproject.toml").read_text() + "\n[tool.coverage.report]\nfail_under = 90\n"
    )
    log = repo.root / "calls.log"
    _logging_tool(repo, "pytest", log, "")
    _logging_tool(
        repo,
        "coverage",
        log,
        "FAILED tests/test_demo.py::test_ok - assert False\n",
        exit_code=1,
        report="80\n",
    )
    repo.tool("ruff", stdout="[]")
    code, out = run(repo, capsys, "check", "--format", "json")
    assert code == 1
    statuses = {r["provider"]: (r["status"], len(r["findings"])) for r in json.loads(out)["results"]}
    assert statuses["pytest"] == ("fail", 1)
    assert statuses["coverage"] == ("fail", 1)
    calls = log.read_text().splitlines()
    assert [c.split()[0] for c in calls] == ["run", "report"]  # pytest itself never ran
    assert calls[0].startswith("run -m pytest -q -rfE")


def test_pytest_runs_alone_when_coverage_is_not_active(repo, capsys) -> None:
    log = repo.root / "calls.log"
    _logging_tool(repo, "pytest", log, "1 passed")
    assert run(repo, capsys, "check", "tests")[0] == 0
    assert log.read_text().startswith("-q -rfE")
