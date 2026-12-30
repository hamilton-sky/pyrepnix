from __future__ import annotations

import json

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config


def _config(repo, limits):
    repo.write(
        "pyrepnix.toml",
        '[performance]\nbaseline = "before.json"\nreport = "after.json"\n'
        '[performance.budgets."tests/test_speed.py::test_speed[a]"]\n' + limits,
    )


def _report(repo, file, mean, samples=None):
    stats = {"mean": mean}
    if samples is not None:
        stats["data"] = samples
    repo.write(file, json.dumps({"benchmarks": [{"fullname": "tests/test_speed.py::test_speed[a]", "stats": stats}]}))


def _check(repo, capsys):
    code = main(["-C", str(repo.root), "--no-color", "check", "performance", "--cache", "--format", "json"])
    (result,) = json.loads(capsys.readouterr().out)["results"]
    return code, result


def test_budgets_and_percent_override_invalidate_cached_measurement(repo, capsys):
    _report(repo, "before.json", 1)
    _report(repo, "after.json", 1.2, [1.0] * 18 + [2.0, 3.0])
    _config(repo, "max-mean-seconds = 1.1\nmax-p95-seconds = 1.9\nmax-regression-percent = 25\n")
    code, result = _check(repo, capsys)
    assert code == 1
    findings = {finding["type"]: finding for finding in result["findings"]}
    assert findings["benchmark-mean-budget"]["metadata"]["currentMeanSeconds"] == 1.2
    assert findings["benchmark-p95-budget"]["metadata"]["currentP95Seconds"] == 2
    assert len(findings) == 2
    _config(repo, "max-mean-seconds = 1.2\nmax-p95-seconds = 2\nmax-regression-percent = 20\n")
    assert _check(repo, capsys)[0] == 0
    _config(repo, "max-regression-percent = 19\n")
    code, result = _check(repo, capsys)
    assert code == 1
    assert [finding["type"] for finding in result["findings"]] == ["benchmark-regression"]


@pytest.mark.parametrize("samples", [None, [], [0], [-1], [True], [float("inf")], [float("nan")], ["1"]])
def test_p95_needs_usable_samples(repo, capsys, samples):
    _config(repo, "max-p95-seconds = 5\n")
    _report(repo, "before.json", 1)
    _report(repo, "after.json", 1, samples)
    code, result = _check(repo, capsys)
    assert code == 2
    assert "stats.data" in result["message"]


def test_missing_budgeted_benchmark_is_incomplete(repo, capsys):
    _config(repo, "max-mean-seconds = 5\n")
    for file in ("before.json", "after.json"):
        repo.write(file, '{"benchmarks": [{"name": "another", "stats": {"mean": 1}}]}')
    code, result = _check(repo, capsys)
    assert code == 2
    assert "missing budgeted benchmarks" in result["message"]


@pytest.mark.parametrize("budget", [{}, {"max-p95-seconds": 0}, {"max-mean-seconds": True}, {"x": 1}])
def test_invalid_budgets(budget):
    with pytest.raises(ConfigError):
        parse_config({"performance": {"baseline": "before.json", "report": "after.json", "budgets": {"case": budget}}})


def test_fresh_runner_requests_samples(repo, capsys):
    import stat
    import sys

    repo.write(
        "pyrepnix.toml",
        '[performance]\nbaseline = "before.json"\nrun = true\n'
        '[performance.budgets."tests/test_speed.py::test_speed[a]"]\nmax-p95-seconds = 1.5\n',
    )
    _report(repo, "before.json", 1)
    current = {"benchmarks": [{"fullname": "tests/test_speed.py::test_speed[a]", "stats": {"mean": 1, "data": [1, 2]}}]}
    script = repo.write(
        ".venv/bin/pytest",
        f"#!{sys.executable}\n"
        "import pathlib, sys\n"
        "assert '--benchmark-save-data' in sys.argv\n"
        "report = pathlib.Path(next(arg.split('=', 1)[1] for arg in sys.argv if arg.startswith('--benchmark-json=')))\n"
        f"report.write_text({json.dumps(current)!r})\n",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    code, result = _check(repo, capsys)
    assert code == 1
    assert result["findings"][0]["type"] == "benchmark-p95-budget"
