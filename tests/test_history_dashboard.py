from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from pyrepnix import dashboard, history
from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config
from pyrepnix.reporting.terminal import Painter


@pytest.fixture
def project(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path.parent / (tmp_path.name + "-state")))
    repo.tool("pytest")
    repo.tool("ruff", stdout="[]")
    return repo


def test_opt_in_isolation_and_privacy(project, capsys):
    root = project.root
    args = ["-C", str(root)]
    assert main([*args, "check"]) == 0
    assert main([*args, "history"]) == 0
    assert "No recorded checks" in capsys.readouterr().out
    assert not history.location(root).exists()
    assert main([*args, "check", "--record"]) == 0
    project.tool("pytest", stdout="FAILED tests/test_demo.py::test_ok - secret-text\n", exit_code=1)
    assert main([*args, "check", "--record"]) == 1
    capsys.readouterr()
    assert main([*args, "history", "--format", "json"]) == 0
    text = capsys.readouterr().out
    report = json.loads(text)
    assert "secret-text" not in text and str(root) not in text
    assert report["healthy"] == 1
    assert report["delta"]["findings"] == 1 and report["delta"]["new"] == 1
    assert [r["status"] for r in report["runs"]] == ["findings", "healthy"]
    assert history.read(root.parent, 10) == []
    assert main([*args, "history"]) == 0
    assert "+1 findings" in capsys.readouterr().out
    project.write("pyrepnix.toml", "broken=[")
    assert main([*args, "dashboard", "--once"]) == 0
    output = capsys.readouterr().out
    assert "FINDINGS" in output and "pytest" in output and "vs previous" in output
    assert "\033" not in output


def test_errors_and_noncomparable_runs(project, capsys):
    args = ["-C", str(project.root), "check", "--record"]
    assert main(args) == 0
    project.write("pyrepnix.toml", '[categories]\nlint="off"')
    assert main(args) == 0
    runs = history.read(project.root, 5)
    assert history.trend(runs)["delta"] is None
    project.tool("pytest", exit_code=5)
    assert main(args) == 2
    runs = history.read(project.root, 5)
    assert history.trend(runs)["incomplete"] == 1 and history.trend(runs)["delta"] is None
    assert "incomplete" in history.render(runs)
    assert len(history.read(project.root, 1)) == 1


@pytest.mark.parametrize("params", [["--plan"], ["lint"], ["--changed"], ["--write-baseline"], ["--probes"]])
def test_record_requires_full_checks(params):
    with pytest.raises(SystemExit) as error:
        main(["check", "--record", *params])
    assert error.value.code == 2


def test_history_storage_and_limit(project, monkeypatch, capsys):
    root = project.root
    monkeypatch.setattr(history, "MAX_RUNS", 4)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda i: history.record(root, {"i": i}), range(8)))
    assert len(history.read(root, 4)) == 4
    assert main(["-C", str(root), "history", "--limit", "0"]) == 2
    assert "between 1 and 4" in capsys.readouterr().err
    history.location(root).write_bytes(b"corrupt")
    assert main(["-C", str(root), "dashboard"]) == 2
    assert "could not read history" in capsys.readouterr().err
    assert main(["-C", str(root), "check", "--record"]) == 2
    assert "could not record" in capsys.readouterr().err


def test_terminal_paging_filter_and_restore(project, capsys, monkeypatch):
    assert main(["-C", str(project.root), "check", "--record"]) == 0
    capsys.readouterr()
    runs = history.read(project.root, 1)
    runs[0]["results"][0]["provider"] = "unsafe\033[X"
    text, _, pages = dashboard.frame(runs, Painter(False), width=35, height=10)
    assert pages > 1 and "unsafe?[X" in text and max(map(len, text.splitlines())) < 35
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    keys = iter("jkonfsq")
    monkeypatch.setattr(dashboard, "_read_key", lambda: next(keys))
    dashboard.display(runs * 2, Painter(False))
    output = capsys.readouterr().out
    assert "CHECK 2 of 2" in output and "No matching checks" in output
    assert "slowest first" in output and output.endswith("\033[?1049l")


@pytest.mark.parametrize(
    "config",
    [
        {"api-compatibility": {"paths": []}},
        {"api-compatibility": {"paths": ["../other"]}},
        {"api-compatibility": {"paths": ["src"], "baseline": "/outside"}},
        {"performance": {"report": "data.json"}},
        {"performance": {"report": "data.json", "baseline": "./data.json"}},
        {"performance": {"report": "new", "baseline": "old", "max-regression-percent": float("nan")}},
        {"performance": {"report": "new", "baseline": "old", "max-regression-percent": -1}},
        {"custom-checks": [{"id": "x", "command": "true", "category": "ci", "depends-on": ["a", "a"]}]},
    ],
)
def test_invalid_release_settings(config):
    with pytest.raises(ConfigError):
        parse_config(config)


def test_policy_changes_suppress_deltas(project):
    args = ["-C", str(project.root), "check", "--record"]
    assert main(args) == 0
    project.write("pyrepnix.toml", '[categories]\nduplication="off"')
    assert main(args) == 0
    runs = history.read(project.root, 2)
    assert len(runs[0]["results"]) == len(runs[1]["results"])
    assert history.trend(runs)["delta"] is None


def test_custom_check_cannot_shadow_a_builtin():
    with pytest.raises(ConfigError, match="reserved"):
        parse_config({"custom-checks": [{"id": "ruff", "command": "other", "category": "lint"}]})


def test_current_dashboard_is_transient_by_default(project, capsys):
    args = ["-C", str(project.root), "check", "--dashboard"]
    assert main(args) == 0
    assert "HEALTHY" in capsys.readouterr().out
    assert not history.location(project.root).exists()
    project.tool("pytest", exit_code=1)
    assert main([*args, "--record"]) == 1
    assert "FINDINGS" in capsys.readouterr().out
    assert len(history.read(project.root, 5)) == 1
    with pytest.raises(SystemExit):
        main([*args, "--format", "json"])
