import json

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config


@pytest.mark.parametrize(
    "browser",
    [
        {"engine": "edge"},
        {"interactions": []},
        {"visual-regression": ["."]},
        {"runtime-accessibility": ["../unsafe"]},
        {"interactions": ["--help"]},
    ],
)
def test_reject_browser_options(browser):
    with pytest.raises(ConfigError):
        parse_config({"browser": browser})


def test_policy_provenance_and_drift(repo, capsys):
    repo.tool("ruff", stdout="[]")
    policy = repo.write("company.toml", '[policy]\nname="Team"\nversion="1"\nmax-complexity=3\n')
    repo.write("lib.py", "def f(): return 2\n")

    def invoke(*args):
        code = main(["-C", str(repo.root), *args, "--format", "json"])
        return code, json.loads(capsys.readouterr().out)

    code, fleet = invoke("policy", str(policy), ".")
    assert code == 1 and fleet["repositories"][0]["drift"]
    for args in (
        ("audit",),
        ("audit", "--scopes"),
        ("explain", "lint"),
        ("check", "lint", "--plan"),
        ("check", "lint"),
    ):
        code, data = invoke(*args, "--policy", str(policy))
        assert code == 0, (args, data.get("missingRequired"), data.get("summary"))
        assert data.get("inputs", data)["organizationPolicy"]["sha256"] == fleet["policy"]["sha256"]


def test_partial_run_cannot_bypass_policy(repo, capsys):
    file = repo.write("team.toml", '[policy]\nname="Team"\nversion="1"\nrequired-categories=["tests"]\n')
    for flags in (["lint"], ["--changed"], ["--probes"]):
        assert main(["-C", str(repo.root), "check", *flags, "--policy", str(file)]) == 2
        assert "partial run" in capsys.readouterr().err
