"""Execution of explicitly selected project-owned Playwright suites."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from pyrepnix.core.models import Finding
from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.execution import TESTS_TIMEOUT_KEY, _failed_to_run
from pyrepnix.providers.regression_data import RegressionError, inside
from pyrepnix.providers.reports import read_counts, report_stamp
from pyrepnix.runners.command import run_command

_PLUGIN = "_pyrepnix_browser_evidence"


def _suite_paths(inp: RunInput, category: str) -> list[str]:
    selected = inp.config.browser_suites.get(category, [])
    if not selected:
        raise RegressionError(f"Configure browser.{category} with explicit pytest suite paths.")
    paths = []
    for raw in selected:
        path = inside(inp.ctx.root, raw)
        if path.resolve() == inp.ctx.root.resolve():
            raise RegressionError(f"Select a specific browser suite, not the repository root: {raw!r}.")
        if not (path.is_file() or path.is_dir()):
            raise RegressionError(f"Missing browser suite path: {raw!r}.")
        resolved = path.resolve()
        scopes = [(scope.path, inp.ctx.root.resolve() / scope.path) for scope in inp.ctx.scopes]
        owner = max(
            (scope for scope in scopes if resolved.is_relative_to(scope[1])),
            key=lambda scope: len(scope[1].parts),
            default=(".", inp.ctx.root.resolve()),
        )
        if inp.config.mode(category, owner[0]) == "off":
            raise RegressionError(f"Browser suite {raw!r} belongs to disabled scope {owner[0]!r}.")
        for scope, directory in scopes:
            if scope != "." and directory.is_relative_to(resolved) and inp.config.mode(category, scope) == "off":
                raise RegressionError(f"Browser suite {raw!r} includes disabled scope {scope!r}.")
        paths.append(str(resolved))
    return paths


def _run_browser(inp: RunInput, provider: str, category: str) -> Outcome:
    try:
        paths = _suite_paths(inp, category)
        # Even a repeated invocation with the same RunInput gets its own
        # fresh reports, browser artifacts and evidence marker.
        with TemporaryDirectory(prefix="browser-", dir=inp.tmp) as directory:
            return _execute(inp, provider, category, paths, Path(directory).resolve())
    except (OSError, RegressionError) as error:
        return Outcome(error=str(error))


def _execute(inp: RunInput, provider: str, category: str, paths: list[str], private: Path) -> Outcome:
    report = private / "pytest.xml"
    shutil.copyfile(Path(__file__).with_name("_browser_evidence.py"), private / f"{_PLUGIN}.py")
    # Override addopts to exclude implicit selections, report destinations,
    # snapshot-update switches, and any other ambient invocation options.
    args = [
        *inp.command,
        "-o",
        "addopts=",
        "-p",
        "no:cacheprovider",
        "-p",
        _PLUGIN,
        "-q",
        "-rfE",
        "--color=no",
        f"--browser={inp.config.browser_engine}",
        f"--output={private / 'artifacts'}",
        f"--junitxml={report}",
        "--",
        *paths,
    ]
    env = {
        "PYTHONPATH": os.pathsep.join(filter(None, [str(private), os.getenv("PYTHONPATH")])),
        "PYTEST_ADDOPTS": "",
    }
    result = run_command(args, inp.ctx.root, inp.timeout, env)
    if error := _failed_to_run(result, provider, TESTS_TIMEOUT_KEY):
        return Outcome(error=error, commands=[result])
    if result.exit_code not in (0, 1):
        return Outcome(
            error=f"{provider} exited with code {result.exit_code}.\n{result.output[-2000:]}",
            commands=[result],
        )
    outcome = Outcome(commands=[result])
    try:
        if report_stamp(private, report) is None:
            raise ValueError("missing private pytest report")
        counts = read_counts(report)
        outcome.test_counts = counts
        outcome.observed_test_call = report_stamp(private, private / "browser-executed") is not None
    except (OSError, ValueError, RecursionError) as error:
        outcome.error = f"Incomplete browser run ({error})."
        return outcome
    if not outcome.observed_test_call or not counts.executed:
        outcome.error = "No Playwright browser fixture was consumed by an executed test call."
    elif counts.errored:
        outcome.error = "Browser test setup or teardown failed."
    elif (result.exit_code == 0) != (counts.failed == 0):
        outcome.error = "Browser test exit code contradicts the private pytest report."
    elif counts.failed:
        parsed = n.pytest(result.stdout, str(inp.ctx.root))
        outcome.findings = [
            Finding(
                provider,
                category,
                "browser-test-failed",
                "error",
                finding.message,
                rule_id=f"{provider}/test-failed",
                file=finding.file,
                line=finding.line,
                metadata=finding.metadata,
            )
            for finding in parsed
        ] or [
            Finding(
                provider,
                category,
                "browser-test-failed",
                "error",
                f"{counts.failed} browser suite test(s) failed.",
                rule_id=f"{provider}/test-failed",
            )
        ]
    return outcome


def _provider(category: str, suffix: str, name: str, description: str) -> Provider:
    provider = f"playwright-{suffix}"

    def run(inp: RunInput) -> Outcome:
        return _run_browser(inp, provider, category)

    return Provider(
        id=provider,
        name=name,
        category=category,
        packages=("pytest-playwright",),
        binary="pytest",
        description=description,
        docs="https://playwright.dev/python/docs/test-runners",
        run=run,
        applies=lambda ctx: False,
        applies_by_config=lambda config: bool(config.browser_suites.get(category)),
        configured_check=lambda ctx, config: bool(config.browser_suites.get(category)),
        priority="advanced",
    )


BROWSER_PROVIDERS = (
    _provider("interactions", "interactions", "Playwright interactions", "Executes application interaction tests."),
    _provider("visual-regression", "visual", "Playwright visual regression", "Executes project screenshot assertions."),
    _provider(
        "runtime-accessibility",
        "accessibility",
        "Playwright accessibility",
        "Executes project browser-based accessibility assertions.",
    ),
)
