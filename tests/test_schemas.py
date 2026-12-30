from __future__ import annotations

import json

import pytest
from jsonschema import Draft202012Validator, ValidationError

from pyrepnix.cli import main
from pyrepnix.schemas import get_schema, list_schemas


def validate(name, report):
    validator = Draft202012Validator(get_schema(name), format_checker=Draft202012Validator.FORMAT_CHECKER)
    validator.validate(report)
    with pytest.raises(ValidationError):
        validator.validate({**report, "schemaVersion": 2})


def run(repo, capsys, *args):
    main(["-C", str(repo.root), "--no-color", *args])
    return json.loads(capsys.readouterr().out)


def test_schema_registry():
    names = list_schemas()
    assert names == tuple(sorted(set(names)))
    for name in names:
        Draft202012Validator.check_schema(get_schema(name))
    assert get_schema("plan") == get_schema("check-plan")
    with pytest.raises(ValueError, match="Unknown schema"):
        get_schema("../unknown")
    schema = get_schema("check")
    schema.clear()
    assert get_schema("check")["type"] == "object"


@pytest.mark.parametrize(
    ("name", "command"),
    [
        ("audit", ["audit"]),
        ("scope-report", ["audit", "--scopes"]),
        ("scope-report", ["explain", "lint"]),
        ("check-plan", ["check", "lint", "--plan"]),
        ("setup-plan", ["setup", "--plan"]),
        ("check", ["check", "lint"]),
    ],
)
def test_versioned_command_reports(repo, capsys, name, command):
    repo.tool(
        "ruff",
        stdout='[{"code":"F401","filename":"example.py","message":"unused import","location":{"row":4}}]',
        exit_code=1,
    )
    validate(name, run(repo, capsys, *command, "--format", "json"))


def test_baseline_file(repo, capsys):
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest", stdout="FAILED tests/test_demo.py::test_ok - boom\n", exit_code=1)
    assert main(["-C", str(repo.root), "check", "--write-baseline"]) == 0
    report = json.loads((repo.root / ".pyrepnix-baseline.json").read_text())
    validate("baseline", report)
    assert report["entries"]
    Draft202012Validator(get_schema("baseline")).validate({"schemaVersion": 1, "entries": [{"fingerprint": "legacy"}]})


def test_api_snapshot_file(repo, capsys):
    repo.write("pyrepnix.toml", '[api-compatibility]\npaths = ["src/demo"]\n')
    repo.write("src/demo/__init__.py", "def greet(name: str = 'world') -> str:\n    return name\n")
    assert main(["-C", str(repo.root), "snapshot", "api"]) == 0
    validate("api-snapshot", json.loads((repo.root / ".pyrepnix-api.json").read_text()))


def test_recorded_history(repo, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest", stdout="FAILED tests/test_demo.py::test_ok - boom\n", exit_code=1)
    main(["-C", str(repo.root), "check", "--record"])
    capsys.readouterr()
    report = run(repo, capsys, "history", "--format", "json")
    assert report["runs"]
    validate("history", report)


def test_policy_inventory(repo, capsys):
    policy = repo.write("org.toml", '[policy]\nname = "Demo"\nversion = "1"\nrequired-categories = ["lint"]\n')
    validate("organization-policy", run(repo, capsys, "policy", str(policy), ".", "--format", "json"))


def test_ci_timing_report(repo, capsys):
    jobs = repo.write(
        "jobs.json",
        json.dumps(
            {
                "jobs": [
                    {
                        "name": "tests",
                        "created_at": "2026-12-16T15:20:00Z",
                        "started_at": "2026-12-16T15:20:05Z",
                        "completed_at": "2026-12-16T15:20:30Z",
                        "run_id": 1,
                    }
                ]
            }
        ),
    )
    validate("ci-timing", run(repo, capsys, "ci-timing", str(jobs), "--format", "json"))


def test_nested_types_and_required_fields(repo, capsys):
    repo.tool("ruff", stdout="[]")
    report = run(repo, capsys, "check", "lint", "--format", "json")
    validator = Draft202012Validator(get_schema("check"))
    report["results"][0]["status"] = "healthy"
    with pytest.raises(ValidationError):
        validator.validate(report)
    report["results"][0]["status"] = "pass"
    del report["summary"]["exitCode"]
    with pytest.raises(ValidationError):
        validator.validate(report)
    with pytest.raises(ValidationError):
        Draft202012Validator(get_schema("baseline")).validate({"schemaVersion": 1, "entries": [{"fingerprint": ""}]})


def test_plan_with_policy(repo, capsys):
    policy = repo.write("org.toml", '[policy]\nname = "Demo"\nversion = "1"\nrequired-categories = ["lint"]\n')
    report = run(repo, capsys, "check", "--plan", "--format", "json", "--policy", str(policy))
    validate("check-plan", report)
    report["organizationPolicy"] = {}
    with pytest.raises(ValidationError):
        Draft202012Validator(get_schema("check-plan")).validate(report)
