"""Performance regression checks against pytest-benchmark measurements."""

from __future__ import annotations

import math
from pathlib import Path

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, RunInput, resolve_command
from pyrepnix.providers.regression_data import RegressionError, inside, read_json
from pyrepnix.providers.testing import PYTEST_PROVIDER
from pyrepnix.runners.command import run_command

PERFORMANCE_ID = "performance"


def _benchmark_means(path: Path, relative: str) -> dict[str, float]:
    data = read_json(path)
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


def _run_benchmarks(inp: RunInput, baseline: dict[str, float]) -> Outcome:
    config, root = inp.config, inp.ctx.root
    command = resolve_command(PYTEST_PROVIDER, inp.ctx)
    if command is None:
        return Outcome(error="pytest is unavailable. Install pytest and pytest-benchmark in the project environment.")
    try:
        paths = [str(inside(root, path)) for path in config.performance_benchmark_paths]
    except RegressionError as error:
        return Outcome(error=str(error))
    report = inp.tmp / "benchmarks.json"
    timeout = config.performance_timeout_seconds or inp.timeout
    # Ignore ambient addopts that could cause a second output destination, and
    # isolate pytest's benchmark storage and JSON output from repository data.
    args = [
        *command,
        "-o",
        "addopts=",
        "-p",
        "no:cacheprovider",
        "--benchmark-only",
        f"--benchmark-storage={inp.tmp / 'storage'}",
        f"--benchmark-json={report}",
        *paths,
    ]
    result = run_command(args, root, timeout, {"PYTEST_ADDOPTS": ""})
    if result.spawn_error:
        return Outcome(error=f"pytest-benchmark could not start: {result.spawn_error}", commands=[result])
    if result.timed_out:
        return Outcome(error=f"pytest-benchmark timed out after {timeout:g}s.", commands=[result])
    if result.exit_code != 0:
        return Outcome(
            error=f"pytest-benchmark exited with code {result.exit_code}.\n{result.output[-2000:]}", commands=[result]
        )
    try:
        current = _benchmark_means(report, "fresh benchmark report")
    except (RegressionError, OSError) as error:
        return Outcome(error=str(error), commands=[result])
    outcome = _compare(inp, baseline, current)
    outcome.commands.append(result)
    return outcome


def _performance_check(inp: RunInput) -> Outcome:
    config, root = inp.config, inp.ctx.root
    if not config.performance_baseline or not (config.performance_report or config.performance_run):
        return Outcome(error="Configure performance.baseline and either performance.report or performance.run = true.")
    try:
        reference = inside(root, config.performance_baseline)
        baseline = _benchmark_means(reference, config.performance_baseline)
        if config.performance_run:
            return _run_benchmarks(inp, baseline)
        assert config.performance_report
        measurement = inside(root, config.performance_report)
        if reference.is_file() and measurement.is_file() and reference.samefile(measurement):
            raise RegressionError("Performance reference and current measurement must be different files.")
        current = _benchmark_means(measurement, config.performance_report)
    except (RegressionError, OSError) as error:
        return Outcome(error=str(error))
    return _compare(inp, baseline, current)


def _compare(inp: RunInput, baseline: dict[str, float], current: dict[str, float]) -> Outcome:
    config = inp.config
    maximum = config.performance_max_regression_percent
    missing = sorted(set(baseline) - current.keys())
    findings = []
    for name in sorted(baseline.keys() & current.keys()):
        before, after = baseline[name], current[name]
        change = (after / before - 1) * 100
        if change <= maximum or math.isclose(change, maximum, rel_tol=1e-12, abs_tol=1e-12):
            continue
        # pytest node IDs normally start with the repository-relative test file.
        source, separator, _ = name.partition("::")
        file = config.performance_report
        if config.performance_run and separator and inp.ctx.has_file(source):
            file = source
        findings.append(
            Finding(
                PERFORMANCE_ID,
                PERFORMANCE_ID,
                "benchmark-regression",
                "error",
                f"Benchmark {name} slowed by {change:.2f}% (limit {maximum:g}%).",
                rule_id=f"{PERFORMANCE_ID}/benchmark-regression",
                file=file,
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
