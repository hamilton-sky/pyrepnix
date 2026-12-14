from __future__ import annotations

import json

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
    repo.tool("pytest", stdout="1 passed")
    assert run(repo, capsys, "check", "--prune-baseline")[0] == 0
    data = json.loads((repo.root / ".pyrepnix-baseline.json").read_text())
    assert data["entries"] == []


def test_coverage_threshold(repo, capsys) -> None:
    repo.write("requirements-dev.txt", "coverage\n")
    with (repo.root / "pyproject.toml").open("a") as fh:
        fh.write("\n[tool.pyrepnix.policies.coverage]\nlines = 90\n")
    repo.tool("coverage", stdout="85\n")
    code, out = run(repo, capsys, "check", "coverage", "--format", "json")
    assert code == 1
    [result] = json.loads(out)["results"]
    assert result["findings"][0]["message"] == "Line coverage is 85.0%, below the required 90%."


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
