import json
import subprocess

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config
from pyrepnix.providers.base import RunInput
from pyrepnix.providers.coverage_policy import detailed_report
from pyrepnix.repository.detect import detect_repository
from pyrepnix.runners.command import CommandResult
from pyrepnix.runners.command import run_command as real


@pytest.mark.parametrize(
    "data",
    [
        {"strict": "yes"},
        {"workspace": {"verify-coverage": 1}},
        {"package": {"max-wheel-size-mb": -1}},
        {"package": {"verify-install": True}},
        {"policies": {"coverage": {"branches": True}}},
        {"policies": {"coverage": {"changed-lines": 101}}},
    ],
)
def test_policy_validation(data):
    with pytest.raises(ConfigError):
        parse_config(data)


def test_branch_and_changed_line_policies(tmp_path, monkeypatch):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    source = tmp_path / "module.py"
    source.write_text("def f(x):\n    return x\n")
    git("add", "module.py")
    git("-c", "user.name=test", "-c", "user.email=test@example.org", "commit", "-qm", "before")
    source.write_text("def f(x):\n    if x:\n        return 42\n    return x\n")
    config = parse_config({"policies": {"coverage": {"branches": 80, "changed-lines": 90, "lines": 75}}})
    inp = RunInput(detect_repository(tmp_path), config, ["coverage"], 10, tmp_path)
    data = {
        "meta": {"branch_coverage": True},
        "totals": {"covered_lines": 3, "num_statements": 4, "covered_branches": 1, "num_branches": 2},
        "files": {"module.py": {"executed_lines": [1, 2, 4], "missing_lines": [3]}},
    }
    (tmp_path / "coverage.json").write_text(json.dumps(data))
    run = CommandResult(["coverage", "run"], "", "", 0, 1)
    monkeypatch.setattr(
        "pyrepnix.providers.coverage_policy.run_command",
        lambda args, *rest: run if args[0] == "coverage" else real(args, *rest),
    )
    result = detailed_report(inp, run, {})
    assert result.error is None
    assert [item.rule_id for item in result.findings] == ["coverage/branches", "coverage/changed-lines"]
    (tmp_path / "extra.py").write_text("a = 2\n")
    inp.ctx = detect_repository(tmp_path)
    assert "No coverage evidence" in detailed_report(inp, run, {}).error


def test_graph_and_monorepo_cli(tmp_path, capsys):
    (tmp_path / "pyproject.toml").write_text('[project]\nname="root"\ndependencies=["child", "httpx==0.26"]')
    sub = tmp_path / "child"
    sub.mkdir()
    (sub / "pyproject.toml").write_text('[project]\nname="child"\ndependencies=["httpx==0.27"]')
    assert main(["-C", str(tmp_path), "graph", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["edges"][0]["target"] == "child"
    assert main(["-C", str(tmp_path), "check", "monorepo", "--format", "json"]) == 1
    assert json.loads(capsys.readouterr().out)["summary"]["findings"] == 1
