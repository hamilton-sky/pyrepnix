from __future__ import annotations

import json

from pyrepnix.cli import main

RUFF_FINDING = json.dumps(
    [{"code": "F401", "message": "unused", "filename": "src/demo/__init__.py", "location": {"row": 1, "column": 1}}]
)


def run(repo, capsys, *args: str) -> tuple[int, str]:
    code = main(["--no-color", "-C", str(repo.root), *args])
    return code, capsys.readouterr().out


def test_audit_reports_coverage_and_recommendations(repo, capsys) -> None:
    repo.tool("ruff")
    repo.tool("pytest")
    code, out = run(repo, capsys, "audit", "--format", "json")
    assert code == 0
    data = {c["category"]: c for c in json.loads(out)["categories"]}
    assert data["lint"]["coverage"] == "covered"
    assert data["tests"]["coverage"] == "covered"
    assert data["format"]["coverage"] == "partial"  # ruff installed, but ruff format is not configured or used
    assert data["types"]["coverage"] == "missing"
    assert data["types"]["recommendation"]["provider"] == "mypy"
    assert data["release"]["coverage"] == "covered"  # built-in check


def test_audit_text(repo, capsys) -> None:
    code, out = run(repo, capsys, "audit")
    assert code == 0
    assert "Recommended next steps" in out and "mypy" in out


def test_check_healthy(repo, capsys) -> None:
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest", stdout="1 passed")
    code, out = run(repo, capsys, "check")
    assert code == 0, out
    assert "Result: healthy" in out


def test_check_findings_then_baseline(repo, capsys) -> None:
    repo.tool("ruff", stdout=RUFF_FINDING)
    repo.tool("pytest", stdout="FAILED tests/test_demo.py::test_ok - assert False\n", exit_code=1)
    code, out = run(repo, capsys, "check", "--format", "json")
    assert code == 1
    report = json.loads(out)
    assert report["summary"]["findings"] == 2
    assert {r["provider"]: r["status"] for r in report["results"]} == {
        "ruff": "fail",
        "pytest": "fail",
        "release-metadata": "pass",
    }

    assert run(repo, capsys, "check", "--write-baseline")[0] == 0
    assert (repo.root / ".pyrepnix-baseline.json").is_file()
    code, out = run(repo, capsys, "check", "--details")
    assert code == 0, out
    assert "2 in baseline" in out


def test_check_single_category_and_sarif(repo, capsys) -> None:
    repo.tool("ruff", stdout=RUFF_FINDING)
    repo.tool("pytest", exit_code=1)
    code, out = run(repo, capsys, "check", "lint", "--format", "sarif")
    assert code == 1
    sarif = json.loads(out)
    [result] = sarif["runs"][0]["results"]
    assert result["ruleId"] == "ruff/F401"
    assert result["locations"][0]["physicalLocation"]["region"]["startLine"] == 1


def test_github_annotations(repo, capsys) -> None:
    repo.tool("ruff", stdout=RUFF_FINDING)
    code, out = run(repo, capsys, "check", "lint", "--format", "github")
    assert code == 1
    assert out.startswith("::warning file=src/demo/__init__.py,line=1,col=1,title=ruff (lint)::F401")


def test_required_category_without_provider_exits_2(repo, capsys) -> None:
    with (repo.root / "pyproject.toml").open("a") as fh:
        fh.write('\n[tool.pyrepnix.categories]\ntypes = { mode = "required" }\n')
    repo.tool("ruff", stdout="[]")
    code, out = run(repo, capsys, "check")
    assert code == 2
    assert "Type safety is required" in out


def test_declared_tool_missing_is_a_check_error(repo, capsys) -> None:
    # ruff and pytest are declared in dependency-groups but no executable exists.
    code, out = run(repo, capsys, "check")
    assert code == 2
    assert "could not run" in out


def test_tool_crash_is_a_check_error(repo, capsys) -> None:
    repo.tool("ruff", stderr="boom", exit_code=2)
    repo.tool("pytest")
    code, _ = run(repo, capsys, "check", "lint")
    assert code == 2


def test_custom_check(repo, capsys) -> None:
    import sys

    with (repo.root / "pyproject.toml").open("a") as fh:
        fh.write(
            "\n[[tool.pyrepnix.custom-checks]]\n"
            'id = "no-print"\nname = "No print"\ncategory = "lint"\n'
            f'command = ["{sys.executable}", "-c", "raise SystemExit(1)"]\n'
        )
    repo.tool("ruff", stdout="[]")
    code, out = run(repo, capsys, "check", "lint")
    assert code == 1
    assert "No print" in out


def test_invalid_config_exits_2(repo, capsys) -> None:
    with (repo.root / "pyproject.toml").open("a") as fh:
        fh.write("\n[tool.pyrepnix]\nunknown = 1\n")
    assert main(["-C", str(repo.root), "check"]) == 2
