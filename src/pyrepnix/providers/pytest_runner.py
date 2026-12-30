"""Pytest and coverage execution, including a shared run when both are enabled."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
from pathlib import Path

from pyrepnix.core.models import Finding
from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Outcome, RunInput
from pyrepnix.providers.execution import TESTS_TIMEOUT_KEY, _failed_to_run
from pyrepnix.providers.reports import read_counts
from pyrepnix.repository.scopes import scope_of
from pyrepnix.runners.command import CommandResult, run_command

PYTEST_ARGS = ["-q", "-rfE", "--no-header", "-p", "no:cacheprovider", "--color=no"]


_JUNIT_OPTION = re.compile(r"(?<![\w-])(?:--junit-?xml|no:junitxml)\b")


def _junit_args(inp: RunInput) -> list[str]:
    # Respect projects that already write a report or disable pytest's JUnit plugin.
    if _JUNIT_OPTION.search(os.getenv("PYTEST_ADDOPTS", "")):
        return []
    for directory in {inp.ctx.root, inp.cwd}:
        for name in ("pytest.ini", ".pytest.ini", "setup.cfg", "tox.ini", "pyproject.toml", "pytest.toml"):
            with contextlib.suppress(OSError):
                if _JUNIT_OPTION.search((directory / name).read_text(encoding="utf-8", errors="replace")):
                    return []
    return [f"--junitxml={inp.tmp / 'pytest.xml'}"]


def _evidence_env(inp: RunInput, junit: list[str]) -> dict[str, str]:
    if junit and not inp.require_property and len(inp.ctx.scopes) == 1:
        return {}
    # Projects may own their JUnit destination or disable JUnit entirely. Observe
    # real call-phase reports without overriding their options or editing their tree.
    module = "_pyrepnix_run_evidence"
    shutil.copyfile(Path(__file__).with_name("_pytest_evidence.py"), inp.tmp / f"{module}.py")
    return {
        "PYTHONPATH": os.pathsep.join(filter(None, [str(inp.tmp), os.getenv("PYTHONPATH")])),
        "PYTEST_PLUGINS": ",".join(filter(None, [os.getenv("PYTEST_PLUGINS"), module])),
    }


def _verify_execution(inp: RunInput, outcome: Outcome) -> None:
    if outcome.error:
        return
    outcome.observed_test_call = (inp.tmp / "executed").exists()
    for evidence in inp.tmp.glob("calls-*.jsonl"):
        try:
            for line in evidence.read_text(encoding="utf-8").splitlines():
                path, property_test = json.loads(line)
                resolved = Path(path).resolve()
                if not resolved.is_relative_to(inp.ctx.root):
                    continue
                relative = resolved.relative_to(inp.ctx.root).as_posix()
                outcome.observed_test_paths.add(relative)
                if property_test:
                    outcome.observed_property_paths.add(relative)
        except (OSError, ValueError, TypeError):
            continue
    property_executed = (inp.tmp / "property").exists()
    if inp.scope is not None:
        property_executed = any(scope_of(path, inp.ctx.scopes) == inp.scope for path in outcome.observed_property_paths)
    if inp.require_property and not property_executed:
        outcome.error = "No Hypothesis property test executed. Check pytest discovery, selection and skips."
    elif (inp.tmp / "started").exists() and not (inp.tmp / "executed").exists():
        outcome.error = "pytest executed no tests."


def _pytest(inp: RunInput) -> Outcome:
    ignores = []
    if inp.scope is not None:
        base = "" if inp.scope == "." else inp.scope + "/"
        ignores = [
            f"--ignore={s.path[len(base) :]}"
            for s in inp.ctx.scopes
            if s.path != inp.scope and s.path.startswith(base) and s.path != "."
        ]
    junit = _junit_args(inp)
    result = run_command(
        [*inp.command, *PYTEST_ARGS, *ignores, *junit], inp.cwd, inp.timeout, _evidence_env(inp, junit)
    )
    outcome = _pytest_outcome(result, inp.cwd, inp.tmp / "pytest.xml")
    _verify_execution(inp, outcome)
    for finding in outcome.findings:
        if inp.scope not in (None, ".") and finding.file and inp.ctx.has_file(f"{inp.scope}/{finding.file}"):
            finding.file = f"{inp.scope}/{finding.file}"
    return outcome


def _pytest_outcome(result: CommandResult, root: Path, report: Path) -> Outcome:
    outcome = _pytest_status(result, root)
    # A project's own configuration can suppress the optional private report.
    try:
        outcome.test_counts = read_counts(report)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RecursionError) as error:
        outcome.error = outcome.error or f"Incomplete pytest run ({error})."
    if outcome.test_counts and (outcome.test_counts.failed or outcome.test_counts.errored) and result.exit_code == 0:
        outcome.error = "Incomplete pytest run: successful exit contradicts the test report."
    return outcome


def _pytest_status(result: CommandResult, root: Path) -> Outcome:
    error = _failed_to_run(result, "pytest", TESTS_TIMEOUT_KEY)
    if error:
        return Outcome(error=error, commands=[result])
    if result.exit_code == 0:
        return Outcome(commands=[result])
    if result.exit_code == 5:
        return Outcome(warning="pytest collected no tests.", commands=[result])
    if result.exit_code == 1:
        findings = n.pytest(result.stdout, str(root)) or n.generic_failure(
            "pytest", "tests", result.output, "pytest reported failing tests."
        )
        for finding in findings:
            finding.category = "tests"
        return Outcome(findings=findings, commands=[result])
    return Outcome(error=f"pytest exited with code {result.exit_code}.\n{result.output[-2000:]}", commands=[result])


def _coverage_run(inp: RunInput, *, with_tests: bool = False) -> tuple[CommandResult, dict[str, str]]:
    env = {"COVERAGE_FILE": str(inp.tmp / ".coverage")}
    branch = ["--branch"] if inp.config.coverage_branches is not None else []
    args = [*inp.command, "run", *branch, "-m", "pytest", *PYTEST_ARGS]
    plugin_env = {}
    if with_tests:
        junit = _junit_args(inp)
        args.extend(junit)
        plugin_env = _evidence_env(inp, junit)
    run = run_command(args, inp.ctx.root, inp.timeout, {**env, **plugin_env})
    return run, env


def _coverage(inp: RunInput) -> Outcome:
    run, env = _coverage_run(inp)
    return _coverage_report(inp, run, env)


def coverage_with_tests(inp: RunInput) -> tuple[Outcome, Outcome]:
    """Run the suite once under coverage and read both results from it: (tests, coverage).

    pytest and coverage.py would otherwise each run the whole suite, doubling `check` on a slow one.
    """
    run, env = _coverage_run(inp, with_tests=True)
    tests = _pytest_outcome(run, inp.ctx.root, inp.tmp / "pytest.xml")
    _verify_execution(inp, tests)
    if tests.error and run.spawn_error:
        tests.error = tests.error.replace("pytest could not start", "coverage could not start")
    return tests, _coverage_report(inp, run, env)


def _coverage_report(inp: RunInput, run: CommandResult, env: dict[str, str]) -> Outcome:
    error = _failed_to_run(run, "coverage", TESTS_TIMEOUT_KEY)
    if error:
        return Outcome(error=error, commands=[run])
    if run.exit_code not in (0, 1):
        return Outcome(error=f"coverage run exited with code {run.exit_code}.\n{run.output[-2000:]}", commands=[run])
    if inp.config.coverage_branches is not None or inp.config.coverage_changed_lines is not None:
        from pyrepnix.providers.coverage_policy import detailed_report

        return detailed_report(inp, run, env)
    report = run_command([*inp.command, "report", "--format=total"], inp.ctx.root, inp.timeout, env)
    if report.exit_code not in (0, 2):
        return Outcome(error=f"coverage report failed.\n{report.output[-2000:]}", commands=[run, report])
    # `--format=total` prints the number first; a fail_under message may follow on stdout.
    match = re.search(r"^\s*(\d+(?:\.\d+)?)\s*$", report.stdout, re.MULTILINE)
    if match:
        total = float(match.group(1))
    else:
        return Outcome(error=f"coverage total could not be read: {report.output[-500:]}", commands=[run, report])
    minimum = inp.config.coverage_min
    if minimum is None:
        fail_under = (inp.ctx.tool.get("coverage", {}).get("report", {}) or {}).get("fail_under")
        minimum = float(fail_under) if isinstance(fail_under, (int, float)) else None
    findings = []
    # coverage.py also reads .coveragerc, setup.cfg and tox.ini. Exit 2 means its threshold failed.
    if (minimum is not None and total < minimum) or (report.exit_code == 2 and inp.config.coverage_min is None):
        if minimum is None and (native := re.search(r"fail-under=(\d+(?:\.\d+)?)", report.output)):
            minimum = float(native.group(1))
        required = f"the required {minimum:g}%" if minimum is not None else "the configured coverage threshold"
        findings.append(
            Finding(
                provider="coverage",
                category="coverage",
                type="coverage-below-threshold",
                severity="error",
                message=f"Line coverage is {total:.1f}%, below {required}.",
                rule_id="coverage/threshold",
                remediation="Add tests for uncovered code, or lower the threshold deliberately.",
            )
        )
    return Outcome(findings=findings, commands=[run, report])
