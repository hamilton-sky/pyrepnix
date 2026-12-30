"""Performance regression checks against pytest-benchmark measurements."""

from __future__ import annotations

import math
from pathlib import Path

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, RunInput
from pyrepnix.providers.regression_data import RegressionError, inside, read_json

PERFORMANCE_ID = "performance"


def _benchmark_means(root: Path, relative: str) -> dict[str, float]:
    data = read_json(inside(root, relative))
    records = data.get("benchmarks") if isinstance(data, dict) else None
    if not isinstance(records, list) or not records:
        raise RegressionError(f"{relative} needs a nonempty pytest-benchmark benchmarks list.")
    means: dict[str, float] = {}
    for record in records:
        if not isinstance(record, dict):
            raise RegressionError(f"Invalid benchmark record in {relative}.")
        name = record.get("fullname", record.get("name"))
        stats = record.get("stats")
        mean = stats.get("mean") if isinstance(stats, dict) else None
        if not isinstance(name, str) or not name.strip() or name in means:
            raise RegressionError(f"Missing or duplicate benchmark name in {relative}: {name!r}.")
        if not isinstance(mean, (int, float)) or isinstance(mean, bool) or not 0 < mean <= 1e308:
            raise RegressionError(f"Benchmark {name!r} in {relative} needs a positive finite stats.mean (seconds).")
        means[name] = float(mean)
    return means


def _performance_check(inp: RunInput) -> Outcome:
    config, root = inp.config, inp.ctx.root
    if not config.performance_baseline or not config.performance_report:
        return Outcome(
            error="Configure performance.baseline and performance.report with measured benchmark JSON paths."
        )
    try:
        reference = inside(root, config.performance_baseline)
        measurement = inside(root, config.performance_report)
        if reference.is_file() and measurement.is_file() and reference.samefile(measurement):
            raise RegressionError("Performance reference and current measurement must be different files.")
        baseline = _benchmark_means(root, config.performance_baseline)
        current = _benchmark_means(root, config.performance_report)
    except (RegressionError, OSError) as error:
        return Outcome(error=str(error))
    maximum = config.performance_max_regression_percent
    missing = sorted(set(baseline) - current.keys())
    findings = []
    for name in sorted(baseline.keys() & current.keys()):
        before, after = baseline[name], current[name]
        change = (after / before - 1) * 100
        if change <= maximum or math.isclose(change, maximum, rel_tol=1e-12, abs_tol=1e-12):
            continue
        findings.append(
            Finding(
                PERFORMANCE_ID,
                PERFORMANCE_ID,
                "benchmark-regression",
                "error",
                f"Benchmark {name} slowed by {change:.2f}% (limit {maximum:g}%).",
                rule_id=f"{PERFORMANCE_ID}/benchmark-regression",
                file=config.performance_report,
                remediation="Investigate the slowdown and repeat the benchmark under comparable conditions.",
                metadata={
                    "benchmark": name,
                    "fingerprint": name,
                    "baselineMeanSeconds": before,
                    "currentMeanSeconds": after,
                    "maxRegressionPercent": maximum,
                },
            )
        )
    missing_error = f"Current report is missing baseline benchmarks: {', '.join(missing)}." if missing else None
    return Outcome(findings=findings, error=missing_error, message=f"Compared {len(baseline)} benchmark means.")
