from __future__ import annotations

import json
import sys

import pytest

from pyrepnix.cli import main


def run(repo, capsys, *args: str) -> tuple[int, str]:
    code = main(["--no-color", "-C", str(repo.root), *args])
    return code, capsys.readouterr().out


def test_categories_command(capsys) -> None:
    assert main(["categories"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("types") and "package-health" in out


def test_audit_markdown_and_details(repo, capsys) -> None:
    repo.tool("ruff")
    code, out = run(repo, capsys, "audit", "--format", "markdown")
    assert code == 0 and "| Linting | covered | Ruff |" in out and "## Recommendations" in out
    code, out = run(repo, capsys, "audit", "--details")
    assert "ruff declared in dependency-groups.dev" in out


def test_brief_output_shows_an_actionable_finding(repo, capsys) -> None:
    repo.tool("ruff", stdout='[{"code":"F401","filename":"example.py","message":"unused import","location":{"row":4}}]')
    code, out = run(repo, capsys, "check", "lint")
    assert code == 1 and "example.py:4" in out and "F401: unused import" in out
    assert "--details" in out


@pytest.mark.parametrize("fmt", ["text", "json", "markdown", "sarif", "github"])
def test_only_new_filters_reviewed_findings_in_every_format(repo, capsys, fmt) -> None:
    repo.tool("ruff", stdout="[]")
    old = "FAILED tests/test_demo.py::test_old - reviewed\n"
    repo.tool("pytest", stdout=old, exit_code=1)
    assert run(repo, capsys, "check", "--write-baseline")[0] == 0
    repo.tool("pytest", stdout=old + "FAILED tests/test_demo.py::test_new - regression\n", exit_code=1)
    code, out = run(repo, capsys, "check", "--only-new", "--format", fmt)
    assert code == 1 and "test_new" in out and "test_old" not in out
    if fmt == "json":
        summary = json.loads(out)["summary"]
        assert summary["newFindings"] == summary["existingFindings"] == 1


def test_markdown_report_and_output_file(repo, capsys) -> None:
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest", stdout="FAILED tests/test_demo.py::test_ok - boom\n", exit_code=1)
    target = repo.root / "report.md"
    code, _ = run(repo, capsys, "check", "--format", "markdown", "--output", str(target))
    assert code == 1
    text = target.read_text()
    assert (
        text.startswith("# pyrepnix check: findings")
        and "`tests/test_demo.py` tests/test_demo.py::test_ok: boom" in text
    )


def test_prune_baseline_drops_resolved(repo, capsys) -> None:
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest", stdout="FAILED tests/test_demo.py::test_ok - boom\n", exit_code=1)
    assert run(repo, capsys, "check", "--write-baseline")[0] == 0
    script = repo.root / ".venv" / "bin" / "pytest"
    script.write_text(f"#!{sys.executable}\nimport pytest\nraise SystemExit(pytest.main())\n")
    assert run(repo, capsys, "check", "--prune-baseline")[0] == 0
    data = json.loads((repo.root / ".pyrepnix-baseline.json").read_text())
    assert data["entries"] == []


def test_category_baseline_update_is_rejected(repo, capsys) -> None:
    baseline = repo.root / ".pyrepnix-baseline.json"
    baseline.write_text('{"schemaVersion": 1, "entries": []}')
    for option in ("--prune-baseline", "--write-baseline"):
        with pytest.raises(SystemExit) as error:
            run(repo, capsys, "check", "lint", option)
        assert error.value.code == 2
        assert json.loads(baseline.read_text())["entries"] == []


def test_invalid_baseline_reports_error(repo, capsys) -> None:
    (repo.root / ".pyrepnix-baseline.json").write_text("[]")
    assert main(["--no-color", "-C", str(repo.root), "check"]) == 2
    assert "Invalid baseline" in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--write-baseline", "--prune-baseline"])
def test_incomplete_check_leaves_baseline_intact(repo, capsys, option) -> None:
    baseline = repo.write(".pyrepnix-baseline.json", '{"schemaVersion":1,"entries":[{"fingerprint":"old"}]}')
    before = baseline.read_bytes()
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest")
    repo.write("pyrepnix.toml", '[categories]\ntypes = "required"\n')
    assert main(["-C", str(repo.root), "check", option]) == 2
    err = capsys.readouterr().err
    assert "Type safety is required" in err and "Baseline unchanged" in err
    assert baseline.read_bytes() == before


def test_baseline_write_refuses_to_replace_a_non_baseline_file(repo, capsys) -> None:
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest")
    repo.write("pyrepnix.toml", '[baseline]\npath = "pyproject.toml"\n')
    project = repo.root / "pyproject.toml"
    before = project.read_bytes()
    assert main(["-C", str(repo.root), "check", "--write-baseline"]) == 2
    assert "Invalid baseline" in capsys.readouterr().err
    assert project.read_bytes() == before


def test_failed_baseline_replace_keeps_the_original(repo, capsys, monkeypatch) -> None:
    baseline = repo.write(".pyrepnix-baseline.json", '{"schemaVersion":1,"entries":[{"fingerprint":"old"}]}')
    before = baseline.read_bytes()
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest")

    def refuse_replace(src, dest):
        raise OSError("read-only directory")

    monkeypatch.setattr("pyrepnix.repository.files.os.replace", refuse_replace)
    assert main(["-C", str(repo.root), "check", "--prune-baseline"]) == 2
    assert "read-only directory" in capsys.readouterr().err
    assert baseline.read_bytes() == before
    assert not list(repo.root.glob("*.tmp"))


def test_partial_check_does_not_claim_findings_resolved(repo, capsys) -> None:
    repo.tool("ruff", stdout="[]")
    (repo.root / ".pyrepnix-baseline.json").write_text('{"schemaVersion": 1, "entries": [{"fingerprint": "old"}]}')
    code, out = run(repo, capsys, "check", "lint", "--format", "json")
    assert code == 0
    assert json.loads(out)["summary"]["resolvedFindings"] is None


def test_coverage_threshold(repo, capsys) -> None:
    repo.write("requirements-dev.txt", "coverage\n")
    with (repo.root / "pyproject.toml").open("a") as fh:
        fh.write("\n[tool.pyrepnix.policies.coverage]\nlines = 90\n")
    repo.tool("coverage", stdout="85\n")
    code, out = run(repo, capsys, "check", "coverage", "--format", "json")
    assert code == 1
    [result] = json.loads(out)["results"]
    assert result["findings"][0]["message"] == "Line coverage is 85.0%, below the required 90%."


@pytest.mark.parametrize("output", ["", "{", "{}", "[null]"])
def test_ruff_exit_zero_with_unreadable_report_is_a_check_error(repo, capsys, output) -> None:
    repo.tool("ruff", stdout=output)
    code, out = run(repo, capsys, "check", "lint", "--format", "json")
    assert code == 2
    assert "Ruff output could not be read" in json.loads(out)["results"][0]["message"]


def test_missing_deptry_report_on_failure_is_a_check_error(repo, capsys) -> None:
    repo.tool("deptry", exit_code=1)
    code, out = run(repo, capsys, "check", "dead-code")
    assert code == 2 and "no usable report" in out


def test_category_off_skips_provider(repo, capsys) -> None:
    with (repo.root / "pyproject.toml").open("a") as fh:
        fh.write('\n[tool.pyrepnix.categories]\nlint = "off"\n')
    repo.tool("ruff", stdout="garbage")
    repo.tool("pytest")
    code, out = run(repo, capsys, "check", "--format", "json")
    assert code == 0
    assert "ruff" not in {r["provider"] for r in json.loads(out)["results"]}


def test_release_metadata_flags_missing_fields(repo, capsys) -> None:
    repo.write("pyproject.toml", '[build-system]\nrequires = ["hatchling"]\n[project]\nname = "x"\n')
    (repo.root / "CHANGELOG.md").unlink()
    code, out = run(repo, capsys, "check", "release", "--format", "json")
    assert code == 1
    types = {f["type"] for f in json.loads(out)["results"][0]["findings"]}
    assert {"missing-version", "missing-license", "missing-changelog"} <= types


def test_not_a_python_project(tmp_path, capsys) -> None:
    assert main(["-C", str(tmp_path), "check"]) == 2


# --- scopes in check reports ---------------------------------------------------------------


def _scoped_run(repo):
    from pyrepnix.check import HealthRun
    from pyrepnix.core.models import Finding, HealthResult
    from pyrepnix.repository.detect import detect_repository

    finding = Finding("ruff", "lint", "E1", "error", "bad thing", file="a.py", line=3, scope="pkg/a")
    results = [
        HealthResult("ruff", "Ruff", "lint", "fail", [finding], scope="pkg/a"),
        HealthResult("pytest", "pytest", "tests", "error", message="boom", scope="pkg/b"),
        HealthResult("bandit", "Bandit", "security", "skipped", message="no changed files", scope="pkg/a"),
        HealthResult("mypy", "Mypy", "types", "pass"),
    ]
    return HealthRun(detect_repository(repo.root), results, 1, missing_required=["tests@pkg/b", "lint"])


def test_scoped_text_report(repo) -> None:
    from pyrepnix.reporting.reporters import render_check
    from pyrepnix.reporting.terminal import Painter

    out = render_check(_scoped_run(repo), Painter(False), details=False)
    assert "Ruff [pkg/a]" in out and "pytest [pkg/b]" in out and "Mypy " in out and "Mypy [" not in out
    assert "no changed files" in out
    details = render_check(_scoped_run(repo), Painter(False), details=True)
    assert "error a.py:3 [pkg/a] bad thing" in details
    assert "✘ Tests is required in pkg/b but has no active provider. Run `pyrepnix audit`." in out
    assert "✘ Linting is required but has no active provider." in out


def test_scoped_sarif_github_markdown(repo) -> None:
    from pyrepnix.reporting.reporters import render_github, render_markdown, render_sarif

    run_ = _scoped_run(repo)
    [item] = json.loads(render_sarif(run_))["runs"][0]["results"]
    assert item["properties"] == {"scope": "pkg/a"}
    github = render_github(run_).splitlines()
    assert any("Tests is required in pkg/b" in line for line in github)
    assert any("title=ruff (lint%2C pkg/a)" in line for line in github)
    assert any("title=pytest (tests%2C pkg/b)" in line for line in github)
    md = render_markdown(run_)
    assert "Tests is required in pkg/b" in md
    assert "| Category | Provider | Scope | Status | Findings |" in md
    assert "| Linting | Ruff | pkg/a | fail | 1 |" in md and "| Type safety | Mypy |  | pass | 0 |" in md
    assert "`a.py:3` (pkg/a) bad thing" in md


def test_single_package_reports_have_no_scope(repo, capsys) -> None:
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest", stdout="FAILED tests/test_demo.py::test_ok - boom\n", exit_code=1)
    _, text = run(repo, capsys, "check", "--details")
    assert "[" not in text.replace("[baseline]", "")
    _, sarif = run(repo, capsys, "check", "--format", "sarif")
    assert "properties" not in sarif
    _, github = run(repo, capsys, "check", "--format", "github")
    assert github and "title=pytest (tests)" in github
    _, md = run(repo, capsys, "check", "--format", "markdown")
    assert "Scope" not in md and "| Category | Provider | Status | Findings |" in md
