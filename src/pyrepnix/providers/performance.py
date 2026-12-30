"""Performance regression checks against pytest-benchmark measurements."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, RunInput, resolve_command
from pyrepnix.providers.regression_data import RegressionError, inside, read_json
from pyrepnix.providers.testing import PYTEST_PROVIDER
from pyrepnix.runners.command import run_command

PERFORMANCE_ID = "performance"


@dataclass(frozen=True)
class Benchmark:
    mean: float
    p95: float | None = None


def _benchmark_means(path: Path, relative: str, *, p95_names: set[str] | None = None) -> dict[str, Benchmark]:
    data = read_json(path)
    records = data.get("benchmarks") if isinstance(data, dict) else None
    if not isinstance(records, list) or not records:
        raise RegressionError(f"{relative} needs a nonempty pytest-benchmark benchmarks list.")
    means: dict[str, Benchmark] = {}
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
        p95 = None
        if p95_names and name in p95_names:
            assert isinstance(stats, dict)
            samples = stats.get("data")
            if (
                not isinstance(samples, list)
                or not samples
                or any(type(sample) not in (float, int) or not 0 < sample <= 1e308 for sample in samples)
            ):
                raise RegressionError(
                    f"Benchmark {name!r} in {relative} needs positive finite stats.data timings for its p95 budget."
                )
            p95 = float(sorted(samples)[math.ceil(0.95 * len(samples)) - 1])
        means[name] = Benchmark(float(mean), p95)
    return means


def _p95_names(inp: RunInput) -> set[str]:
    return {name for name, budget in inp.config.performance_budgets.items() if budget.max_p95_seconds is not None}


def _run_benchmarks(inp: RunInput, baseline: dict[str, Benchmark]) -> Outcome:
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
        *(["--benchmark-save-data"] if _p95_names(inp) else []),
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
        current = _benchmark_means(report, "fresh benchmark report", p95_names=_p95_names(inp))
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
        current = _benchmark_means(measurement, config.performance_report, p95_names=_p95_names(inp))
    except (RegressionError, OSError) as error:
        return Outcome(error=str(error))
    return _compare(inp, baseline, current)


def _exceeds(value: float, limit: float) -> bool:
    return value > limit and not math.isclose(value, limit, rel_tol=1e-12)


def _benchmark_file(inp: RunInput, name: str) -> str | None:
    source, separator, _ = name.partition("::")
    if inp.config.performance_run and separator and inp.ctx.has_file(source):
        return source
    return inp.config.performance_report


def _compare(inp: RunInput, baseline: dict[str, Benchmark], current: dict[str, Benchmark]) -> Outcome:
    config = inp.config
    missing = sorted(set(baseline) - current.keys())
    findings = []
    for name in sorted(baseline.keys() & current.keys()):
        budget = config.performance_budgets.get(name)
        maximum = (
            budget.max_regression_percent
            if budget is not None and budget.max_regression_percent is not None
            else config.performance_max_regression_percent
        )
        before, after = baseline[name].mean, current[name].mean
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
                file=_benchmark_file(inp, name),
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
    for name, budget in sorted(config.performance_budgets.items()):
        if name not in current:
            continue
        measurement = current[name]
        for metric, value, limit in (
            ("mean", measurement.mean, budget.max_mean_seconds),
            ("p95", measurement.p95, budget.max_p95_seconds),
        ):
            if value is None or limit is None or not _exceeds(value, limit):
                continue
            rule = f"benchmark-{metric}-budget"
            label = "Mean" if metric == "mean" else "P95"
            findings.append(
                Finding(
                    PERFORMANCE_ID,
                    PERFORMANCE_ID,
                    rule,
                    "error",
                    f"Benchmark {name} {metric} {value:g}s exceeds its {limit:g}s budget.",
                    rule_id=f"{PERFORMANCE_ID}/{rule}",
                    file=_benchmark_file(inp, name),
                    remediation="Investigate the timing and repeat the benchmark under comparable conditions.",
                    metadata={
                        "benchmark": name,
                        "fingerprint": name,
                        f"current{label}Seconds": value,
                        f"max{label}Seconds": limit,
                    },
                )
            )
    errors = []
    if missing:
        errors.append(f"Current report is missing baseline benchmarks: {', '.join(missing)}.")
    missing_budgeted = sorted(config.performance_budgets.keys() - current.keys())
    if missing_budgeted:
        errors.append(f"Current report is missing budgeted benchmarks: {', '.join(missing_budgeted)}.")
    missing_reference = sorted(
        name
        for name, budget in config.performance_budgets.items()
        if budget.max_regression_percent is not None and name not in baseline
    )
    if missing_reference:
        errors.append(f"Baseline report is missing benchmarks with percentage budgets: {', '.join(missing_reference)}.")
    return Outcome(
        findings=findings, error=" ".join(errors) or None, message=f"Compared {len(baseline)} benchmark means."
    )
