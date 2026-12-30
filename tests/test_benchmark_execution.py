from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config


def _config(repo, *, timeout=15):
    repo.write(
        "pyrepnix.toml",
        '[performance]\nbaseline = "before.json"\nrun = true\n'
        f'benchmark-paths = ["tests"]\ntimeout-seconds = {timeout}\n',
    )
    return repo.write("before.json", _report(1.0))


def _report(mean):
    return json.dumps({"benchmarks": [{"fullname": "test_speed", "stats": {"mean": mean}}]})


def _pytest(repo, body):
    script = repo.write(
        ".venv/bin/pytest",
        f"#!{sys.executable}\n"
        "import os, sys, pathlib, time\n"
        "assert '--benchmark-only' in sys.argv\n"
        "assert os.environ['PYTEST_ADDOPTS'] == ''\n"
        "assert '-o' in sys.argv and 'addopts=' in sys.argv\n"
        "assert sys.argv[-1] == str(pathlib.Path.cwd() / 'tests')\n"
        "report = pathlib.Path(next(arg.split('=', 1)[1] for arg in sys.argv if arg.startswith('--benchmark-json=')))\n"
        "assert not report.is_relative_to(pathlib.Path.cwd())\n"
        "assert not report.exists()\n"
        "with pathlib.Path('runs').open('a') as stream: stream.write(str(report) + '\\n')\n" + body,
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


def _cli(repo, capsys, *args):
    code = main(["-C", str(repo.root), "--no-color", *args])
    output = capsys.readouterr()
    return code, json.loads(output.out)


def _check(repo, capsys):
    code, report = _cli(repo, capsys, "check", "performance", "--cache", "--format", "json")
    (result,) = report["results"]
    return code, result


def test_automatic_benchmarks_are_fresh_private_and_opt_in(repo, capsys, monkeypatch):
    reference = _config(repo)
    original = reference.read_bytes()
    _pytest(repo, f"report.write_text({_report(1.3)!r})\n")
    monkeypatch.setenv("PYTEST_ADDOPTS", "--benchmark-json=before.json")
    for args in (("audit",), ("check", "performance", "--plan")):
        code, plan = _cli(repo, capsys, *args, "--format", "json")
        assert code == 0
        if args[0] == "check":
            assert plan["tasks"][0]["exclusive"] is True
    assert not (repo.root / "runs").exists()
    code, result = _check(repo, capsys)
    assert code == 1
    (finding,) = result["findings"]
    assert finding["metadata"]["benchmark"] == "test_speed"
    assert finding["metadata"]["currentMeanSeconds"] == 1.3
    _pytest(repo, f"report.write_text({_report(1.0)!r})\n")
    assert _check(repo, capsys)[0] == 0
    runs = (repo.root / "runs").read_text().splitlines()
    assert len(set(runs)) == len(runs) == 2
    assert not any(Path(path).exists() for path in runs)
    assert reference.read_bytes() == original


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("", "Missing or unreadable JSON file"),
        ("report.write_text('{}')\n", "nonempty"),
        ("report.write_text('broken')\n", "Could not read"),
        ("report.write_text(" + repr(_report(1.0).replace("test_speed", "other")) + ")\n", "missing baseline"),
        ("report.write_text(" + repr(_report(1.0)) + ")\nsys.exit(1)\n", "exited with code 1"),
        ("sys.exit(4)\n", "exited with code 4"),
        ("time.sleep(10)\n", "timed out"),
    ],
)
def test_automatic_benchmark_failure_is_error(repo, capsys, body, message):
    _config(repo, timeout=1 if message == "timed out" else 15)
    _pytest(repo, body)
    code, result = _check(repo, capsys)
    assert code == 2 and result["status"] == "error"
    assert message in result["message"]


def test_automatic_benchmarks_require_pytest_and_valid_reference(repo, capsys):
    reference = _config(repo)
    code, result = _check(repo, capsys)
    assert code == 2 and "pytest is unavailable" in result["message"]
    _pytest(repo, f"report.write_text({_report(1.0)!r})\n")
    reference.unlink()
    assert _check(repo, capsys)[0] == 2
    assert not (repo.root / "runs").exists()


@pytest.mark.parametrize(
    "options",
    [
        {"run": "true"},
        {"run": True, "report": "after.json"},
        {"run": True, "benchmark-paths": ["../outside"]},
        {"run": True, "benchmark-paths": "tests"},
        {"run": True, "timeout-seconds": 0},
        {"run": True, "timeout-seconds": True},
        {"report": "after.json", "timeout-seconds": 1},
    ],
)
def test_automatic_benchmark_config_is_strict(options):
    with pytest.raises(ConfigError):
        parse_config({"performance": {"baseline": "before.json", **options}})


@pytest.mark.parametrize("node", ["tests/test_speed.py::test_speed", "test_speed"])
def test_member_only_live_regression_is_not_silently_discarded(repo, capsys, node):
    reference = _config(repo)
    repo.write("tests/pyproject.toml", '[project]\nname = "member"\n')
    repo.write("tests/test_speed.py", "")
    with (repo.root / "pyrepnix.toml").open("a") as handle:
        handle.write('\n[categories]\nperformance = "off"\n[scopes.tests]\ncategories = {performance = "required"}\n')
    reference.write_text(_report(1.0).replace("test_speed", node))
    current = _report(3.0).replace("test_speed", node)
    _pytest(repo, f"report.write_text({current!r})\n")
    code, result = _check(repo, capsys)
    assert code == 1
    assert result["findings"][0].get("scope") == ("tests" if "::" in node else None)
