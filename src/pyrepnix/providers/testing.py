"""Test, coverage and property-based testing provider definitions."""

from __future__ import annotations

import re

from pyrepnix.providers.base import Provider
from pyrepnix.providers.custom_tests import _test_command, test_command, test_script
from pyrepnix.providers.pytest_runner import _coverage, _pytest
from pyrepnix.providers.unittest_runner import _imports_unittest, _unittest, _uses_pytest
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.repository.scopes import scope_of


def _has_tests(ctx: RepositoryContext) -> bool:
    return bool(ctx.test_files)


def hypothesis_scopes(ctx: RepositoryContext) -> set[str]:
    """The scopes whose test files import Hypothesis."""
    scopes = set()
    for rel in ctx.test_files[:2000]:
        try:
            if re.search(
                r"^\s*(from|import) hypothesis\b", (ctx.root / rel).read_text(encoding="utf-8", errors="replace"), re.M
            ):
                scopes.add(scope_of(rel, ctx.scopes) or ".")
        except OSError:
            continue
    return scopes


def _uses_hypothesis(ctx: RepositoryContext) -> bool:
    return bool(hypothesis_scopes(ctx))


PYTEST_PROVIDER = Provider(
    id="pytest",
    name="pytest",
    category="tests",
    packages=("pytest",),
    binary="pytest",
    description="Runs your test suite.",
    docs="https://docs.pytest.org/",
    run=_pytest,
    tool_sections=("pytest",),
    config_files=("pytest.ini",),
    ini_sections=(("setup.cfg", "tool:pytest"), ("tox.ini", "pytest")),
    zero_config=True,
    priority="baseline",
)

TEST_PROVIDERS: tuple[Provider, ...] = (
    PYTEST_PROVIDER,
    Provider(
        id="unittest",
        name="unittest",
        category="tests",
        packages=(),
        binary=None,
        description="Runs a standard-library unittest suite with `python -m unittest discover`.",
        docs="https://docs.python.org/3/library/unittest.html",
        run=_unittest,
        usage=r"-m\s+unittest\b",
        configured_check=_imports_unittest,
        applies=lambda ctx: ctx.is_python and bool(ctx.test_files) and not _uses_pytest(ctx) and not test_script(ctx),
    ),
    Provider(
        id="test-command",
        name="Test command",
        category="tests",
        packages=(),
        binary=None,
        description="Runs the project's own test command ([tool.pyrepnix.tests] command, or tests/run.sh).",
        docs="https://github.com/hamilton-sky/pyrepnix#configuration",
        run=_test_command,
        configured_check=lambda ctx, cfg: test_command(ctx, cfg) is not None or bool(cfg.test_report),
        applies=lambda ctx: test_script(ctx) is not None,
        applies_by_config=lambda cfg: bool(cfg.test_command or cfg.test_report),
    ),
)


COVERAGE_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="coverage",
        name="coverage.py",
        category="coverage",
        packages=("coverage", "pytest-cov"),
        binary="coverage",
        description="Measures which lines your tests run, with an optional minimum.",
        docs="https://coverage.readthedocs.io/",
        run=_coverage,
        tool_sections=("coverage",),
        config_files=(".coveragerc",),
        ini_sections=(
            ("setup.cfg", "coverage:run"),
            ("tox.ini", "coverage:run"),
            ("setup.cfg", "coverage:report"),
            ("tox.ini", "coverage:report"),
        ),
        usage=r"coverage\s+run|--cov\b",
        configured_check=lambda ctx, cfg: any(
            value is not None for value in (cfg.coverage_min, cfg.coverage_changed_lines, cfg.coverage_branches)
        ),
        applies=_has_tests,
    ),
)


PROPERTY_TESTING_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="hypothesis",
        name="Hypothesis",
        category="property-testing",
        packages=("hypothesis",),
        binary=None,
        description="Property-based tests that run inside pytest.",
        docs="https://hypothesis.readthedocs.io/",
        run=None,
        requires=PYTEST_PROVIDER,
        configured_check=lambda ctx, cfg: _uses_hypothesis(ctx),
        priority="advanced",
        applies=_has_tests,
    ),
)
