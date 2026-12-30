"""The built-in regression providers and public API snapshot command."""

from __future__ import annotations

from pyrepnix.providers.api_compatibility import API_ID, _api_check
from pyrepnix.providers.api_compatibility import write_api_snapshot as write_api_snapshot
from pyrepnix.providers.base import Provider
from pyrepnix.providers.performance import PERFORMANCE_ID, _performance_check
from pyrepnix.providers.regression_data import RegressionError as RegressionError

REGRESSION_PROVIDERS = (
    Provider(
        id=API_ID,
        name="Python API compatibility",
        category=API_ID,
        packages=(),
        binary=None,
        description="Compares public Python API signatures to an explicitly recorded snapshot.",
        docs="https://github.com/hamilton-sky/pyrepnix/blob/main/docs/regressions.md",
        run=_api_check,
        configured_check=lambda ctx, config: bool(config.api_paths),
        applies_by_config=lambda config: bool(config.api_paths),
        priority="advanced",
    ),
    Provider(
        id=PERFORMANCE_ID,
        name="Benchmark regression",
        category=PERFORMANCE_ID,
        packages=(),
        binary=None,
        description="Compares saved or fresh benchmark means against a reference and percentage limit.",
        docs="https://github.com/hamilton-sky/pyrepnix/blob/main/docs/regressions.md",
        run=_performance_check,
        configured_check=lambda ctx, config: bool(
            config.performance_baseline or config.performance_report or config.performance_run
        ),
        applies_by_config=lambda config: bool(
            config.performance_baseline or config.performance_report or config.performance_run
        ),
        priority="advanced",
    ),
)
