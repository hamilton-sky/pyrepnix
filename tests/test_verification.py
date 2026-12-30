from __future__ import annotations

import json
import pathlib
import shutil
import sys

import pytest

from pyrepnix.cli import main


def workspace(repo, category="lint", extra=""):
    repo.write(
        "pyproject.toml",
        f"""[project]
name = "root"
version = "1"
[dependency-groups]
dev = ["ruff"]
[tool.pyrepnix.scopes.member.categories]
{category} = "required"
{extra}
""",
    )
    repo.write("member/pyproject.toml", '[project]\nname = "member"\nversion = "1"\n')
    repo.write("member/module.py", "VALUE = 1\n")


def run(repo, capsys, *args):
    exit_code = main(["-C", str(repo.root), "check", "--format", "json", *args])
    return exit_code, json.loads(capsys.readouterr().out)


def real_ruff(repo):
    binary = pathlib.Path(sys.executable).parent / "ruff"
    if not binary.is_file():
        pytest.skip("Ruff is unavailable")
    shutil.copyfile(binary, repo.root / ".venv/bin/ruff")
    (repo.root / ".venv/bin/ruff").chmod(0o755)


def test_required_member_lint_excluded(repo, capsys):
    workspace(repo, extra='[tool.ruff]\nexclude = ["member"]\n')
    real_ruff(repo)
    code, report = run(repo, capsys, "lint")
    assert code == 2
    assert "lint@member" in report["summary"]["missingRequired"]
    evidence = report["results"][0]["coverageEvidence"]
    member = next(e for e in evidence if e["scope"] == "member")
    assert member["executed"] and not member["verified"]
    assert member["filesExcluded"] == ["member/module.py"]


def test_required_member_lint_covered(repo, capsys):
    workspace(repo)
    real_ruff(repo)
    code, report = run(repo, capsys, "lint", "--cache")
    assert code == 0
    evidence = report["results"][0]["coverageEvidence"]
    assert any(e["scope"] == "member" and e["verified"] for e in evidence)
    assert report["summary"]["cacheHits"] == 0


def test_required_member_custom_command_has_unknown_coverage(repo, capsys):
    workspace(
        repo,
        extra=f"""[tool.pyrepnix.providers]
disable = ["ruff"]
[[tool.pyrepnix.custom-checks]]
id = "root-only"
category = "lint"
command = [{json.dumps(sys.executable)}, "-m", "py_compile", "src/demo/__init__.py"]
""",
    )
    code, report = run(repo, capsys, "lint")
    assert code == 2
    assert "lint@member" in report["summary"]["missingRequired"]


def test_required_member_format_uses_actual_inventory(repo, capsys):
    workspace(repo, "format", '[tool.ruff]\nexclude = ["member"]\n[tool.ruff.format]\n')
    real_ruff(repo)
    code, report = run(repo, capsys, "format")
    assert code == 2
    assert "format@member" in report["summary"]["missingRequired"]
    evidence = report["results"][0]["coverageEvidence"]
    assert any(e["scope"] == "member" and e["filesExcluded"] == ["member/module.py"] for e in evidence)


def test_required_member_format_covered(repo, capsys):
    workspace(repo, "format", "[tool.ruff.format]\n")
    real_ruff(repo)
    code, report = run(repo, capsys, "format")
    assert code == 0
    assert any(e["scope"] == "member" and e["verified"] for e in report["results"][0]["coverageEvidence"])


def test_strict_unknown_explicit_provider(repo, capsys):
    workspace(repo)
    repo.tool("ruff", stdout="[]")
    code, report = run(repo, capsys, "lint", "--strict")
    assert code == 2
    assert "lint@member" in report["summary"]["missingRequired"]


def test_previous_member_file_excluded_cannot_resolve(repo, capsys):
    workspace(repo)
    real_ruff(repo)
    repo.write("member/module.py", "import os\n")
    assert main(["-C", str(repo.root), "check", "--write-baseline"]) == 0
    capsys.readouterr()
    baseline = repo.root / ".pyrepnix-baseline.json"
    previous = baseline.read_bytes()
    workspace(repo, extra='[tool.ruff]\nexclude = ["member"]\n')
    code, report = run(repo, capsys)
    assert code == 2 and report["summary"]["resolvedFindings"] is None
    assert main(["-C", str(repo.root), "check", "--prune-baseline"]) == 2
    assert baseline.read_bytes() == previous


@pytest.mark.parametrize("options", ["", "--junitxml=own.xml", "-p no:junitxml"])
@pytest.mark.parametrize("outside_scope", [False, True])
def test_member_test_execution_requires_scoped_paths(repo, capsys, monkeypatch, options, outside_scope):
    from test_check_integrity import real_pytest

    workspace(repo, "tests", '[project.optional-dependencies]\ntest = ["pytest"]\n')
    repo.write("member/tests/test_member.py", "def test_member(): pass\n")
    real_pytest(repo)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    if outside_scope:
        options += f" {repo.root / 'tests/test_demo.py'}"
    monkeypatch.setenv("PYTEST_ADDOPTS", options)
    code, report = run(repo, capsys, "tests")
    assert code == (2 if outside_scope else 0)
    member = next(r for r in report["results"] if r.get("scope") == "member")
    evidence = next(e for e in member["coverageEvidence"] if e["category"] == "tests")
    assert evidence["verified"] is (not outside_scope)
    assert evidence["filesChecked"] == ([] if outside_scope else ["member/tests/test_member.py"])


@pytest.mark.parametrize("strict", [True, False])
def test_active_auto_property_testing_only_required_in_applicable_scopes(repo, capsys, monkeypatch, strict):
    from test_check_integrity import real_pytest

    pytest.importorskip("hypothesis")
    workspace(repo, "tests", '[project.optional-dependencies]\ntest = ["pytest", "hypothesis"]\n')
    repo.write(
        "member/tests/test_property.py",
        "from hypothesis import given\nfrom hypothesis.strategies import integers\n"
        "@given(integers())\ndef test_property(value): assert isinstance(value, int)\n",
    )
    repo.write(
        "pyrepnix.toml",
        '[categories]\nlint = "off"\n' + ("" if strict else "[workspace]\nverify-coverage = true\n"),
    )
    real_pytest(repo)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    args = ["--strict"] if strict else []
    code, report = run(repo, capsys, *args)
    assert code == 0
    assert report["summary"]["missingRequired"] == []
    member = next(r for r in report["results"] if r.get("scope") == "member")
    assert any(e["category"] == "property-testing" and e["verified"] for e in member["coverageEvidence"])
