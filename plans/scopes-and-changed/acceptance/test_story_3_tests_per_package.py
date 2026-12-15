"""Story 3: Tests per package."""

from __future__ import annotations

import json

from helpers import pytest_calls_by_scope, results, ruff_json

A_FILE = "packages/a/src/pkg_a/core.py"
B_FILE = "packages/b/src/pkg_b/core.py"
ROOT_FILE = "src/rootproj/__init__.py"
A_FAIL = "FAILED tests/test_pkg_a.py::test_ok - assert False\n"


# In a repository with at least one member scope, `pyrepnix check --format json` has one `pytest` result per scope
# with `hasTests` true, each with a `scope` field (`.` for the root)
def test_one_pytest_result_per_scope_with_scope_field(workspace, capsys) -> None:
    code, report = workspace.json(capsys, "check", "--format", "json")
    assert code == 0
    assert sorted(r.get("scope", "<none>") for r in results(report, "pytest")) == [".", "packages/a", "packages/b"]


# and a `command` run with that scope's folder as the working directory.
def test_pytest_runs_with_scope_folder_as_working_directory(workspace, capsys) -> None:
    workspace.json(capsys, "check", "--format", "json")
    assert pytest_calls_by_scope(workspace) == [".", "packages/a", "packages/b"]


# The root run passes `--ignore=<member>` for every member folder inside it, so no test runs twice.
def test_root_run_ignores_every_member_folder(workspace, capsys) -> None:
    workspace.json(capsys, "check", "--format", "json")
    by_cwd = {c["cwd"]: c["argv"] for c in workspace.calls("pytest")}
    assert {"--ignore=packages/a", "--ignore=packages/b"} <= set(by_cwd.get(".", []))
    for member in ("packages/a", "packages/b"):
        assert not [a for a in by_cwd.get(member, []) if a.startswith("--ignore")]


# A failing test in `packages/a/tests/test_a.py` becomes a finding with `"scope": "packages/a"` and
# `"file": "packages/a/tests/test_a.py"` (paths stay relative to the repository root).
def test_failing_member_test_is_a_finding_with_scope_and_repo_relative_file(workspace, capsys) -> None:
    workspace.tool("pytest", by_cwd={"packages/a": (A_FAIL, 1)})
    code, report = workspace.json(capsys, "check", "--format", "json")
    assert code == 1
    failing = [r for r in results(report, "pytest") if r["findings"]]
    assert [r.get("scope") for r in failing] == ["packages/a"]
    [finding] = failing[0]["findings"]
    assert finding["scope"] == "packages/a"
    assert finding["file"] == "packages/a/tests/test_pkg_a.py"


# Findings of providers that run once from the root (ruff, mypy and the rest) carry the `scope` whose path is the
# longest prefix of the finding's file (`.` when no member contains it, none when the finding has no file).
def test_root_provider_findings_carry_longest_prefix_scope(workspace, capsys) -> None:
    workspace.tool("ruff", stdout=ruff_json(A_FILE, B_FILE, ROOT_FILE))
    _, report = workspace.json(capsys, "check", "--format", "json")
    scopes = {f["file"]: f.get("scope") for r in results(report, "ruff") for f in r["findings"]}
    assert scopes == {A_FILE: "packages/a", B_FILE: "packages/b", ROOT_FILE: "."}


def test_finding_without_file_has_no_scope(workspace, capsys) -> None:
    workspace.tool("ruff", stdout="[]", exit_code=1)  # a failure pyrepnix cannot parse: a finding with no file
    _, report = workspace.json(capsys, "check", "--format", "json")
    findings = [f for r in results(report, "ruff") for f in r["findings"]]
    assert findings and all("file" not in f for f in findings)
    assert all("scope" not in f for f in findings)
    assert [r.get("scope") for r in results(report, "pytest")] == [".", "packages/a", "packages/b"]


# The scope is shown wherever a location is shown: text (`pyrepnix check --details`) prints `[packages/a]` after the
# location and the result name `pytest [packages/a]`
def test_text_details_show_scope_after_location_and_in_result_name(workspace, capsys) -> None:
    workspace.tool("ruff", stdout=ruff_json(A_FILE))
    workspace.tool("pytest", by_cwd={"packages/a": (A_FAIL, 1)})
    code, out, _ = workspace.run(capsys, "check", "--details")
    assert code == 1
    assert f"{A_FILE}:1:1 [packages/a]" in out
    assert "pytest [packages/a]" in out


# SARIF results carry `properties.scope`
def test_sarif_results_carry_properties_scope(workspace, capsys) -> None:
    workspace.tool("ruff", stdout=ruff_json(A_FILE, ROOT_FILE))
    code, out, _ = workspace.run(capsys, "check", "--format", "sarif")
    assert code == 1
    sarif = json.loads(out)
    scopes = {
        r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]: r.get("properties", {}).get("scope")
        for r in sarif["runs"][0]["results"]
    }
    assert scopes == {A_FILE: "packages/a", ROOT_FILE: "."}


# GitHub annotations carry it in the title (`pytest (tests, packages/a)`, the comma escaped as %2C)
def test_github_annotation_title_carries_scope(workspace, capsys) -> None:
    workspace.tool("pytest", by_cwd={"packages/a": (A_FAIL, 1)})
    code, out, _ = workspace.run(capsys, "check", "--format", "github")
    assert code == 1
    assert "title=pytest (tests%2C packages/a)" in out
    assert "file=packages/a/tests/test_pkg_a.py" in out


# Markdown result tables gain a Scope column and finding lines name the scope.
def test_markdown_has_scope_column_and_names_scope_in_findings(workspace, capsys) -> None:
    workspace.tool("pytest", by_cwd={"packages/a": (A_FAIL, 1)})
    code, out, _ = workspace.run(capsys, "check", "--format", "markdown")
    assert code == 1
    header = next(line for line in out.splitlines() if line.startswith("| Category"))
    assert "Scope" in [cell.strip() for cell in header.strip("|").split("|")]
    rows = [line for line in out.splitlines() if line.startswith("|") and "pytest" in line]
    assert any("packages/a" in row for row in rows)
    bullets = [line for line in out.splitlines() if line.startswith("- **")]
    assert bullets and all("packages/a" in line for line in bullets)


# In a single-package repository there is no `scope` field on results or findings, text, SARIF, GitHub and Markdown
# output are unchanged, and existing baselines still match (finding fingerprints are unchanged).
def test_single_package_output_has_no_scope_anywhere(single, capsys) -> None:
    assert single.json(capsys, "audit", "--format", "json")[1]["scopes"] == [
        {"path": ".", "name": "solo", "hasTests": True}
    ]
    single.tool("ruff", stdout=ruff_json("src/solo/core.py"))
    single.tool("pytest", stdout="FAILED tests/test_solo.py::test_ok - assert False\n", exit_code=1)
    code, report = single.json(capsys, "check", "--format", "json")
    assert code == 1
    assert all("scope" not in r for r in report["results"])
    assert all("scope" not in f for r in report["results"] for f in r["findings"])
    assert len(results(report, "pytest")) == 1

    _, text, _ = single.run(capsys, "check", "--details")
    assert "src/solo/core.py:1:1 " in text and "[.]" not in text
    assert "pytest [" not in text  # the result name stays plain `pytest`

    _, github, _ = single.run(capsys, "check", "--format", "github")
    assert "title=ruff (lint)::" in github and "title=pytest (tests)::" in github

    _, markdown, _ = single.run(capsys, "check", "--format", "markdown")
    assert "| Category | Provider | Status | Findings |" in markdown

    _, sarif, _ = single.run(capsys, "check", "--format", "sarif")
    assert all("scope" not in r.get("properties", {}) for r in json.loads(sarif)["runs"][0]["results"])

    assert single.run(capsys, "check", "--write-baseline")[0] == 0
    code, out, _ = single.run(capsys, "check")
    assert code == 0 and "2 in baseline" in out
