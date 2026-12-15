"""Story 2: Configure a scope."""

from __future__ import annotations

import pytest
from helpers import add_member, append, install_tools, project_toml, pytest_calls_by_scope, results, ruff_json

A_FILE = "packages/a/src/pkg_a/core.py"
B_FILE = "packages/b/src/pkg_b/core.py"
ROOT_FILE = "src/rootproj/__init__.py"


def finding_files(report: dict, provider: str) -> list[str]:
    return sorted(f["file"] for r in results(report, provider) for f in r["findings"] if "file" in f)


# `[tool.pyrepnix.scopes."packages/a"] categories = { tests = "off" }` in `pyproject.toml` means pytest does not run
# in `packages/a`; other scopes keep the repo-wide mode.
def test_tests_off_in_scope_pyproject_skips_pytest_there(workspace, capsys) -> None:
    append(workspace, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { tests = "off" }\n')
    code, report = workspace.json(capsys, "check", "--format", "json")
    assert code == 0
    assert pytest_calls_by_scope(workspace) == [".", "packages/b"]
    assert sorted(r.get("scope") for r in results(report, "pytest")) == [".", "packages/b"]


# (or `[scopes."packages/a"]` in `pyrepnix.toml`) means pytest does not run in `packages/a`
def test_tests_off_in_scope_pyrepnix_toml_skips_pytest_there(workspace, capsys) -> None:
    workspace.write("pyrepnix.toml", '[scopes."packages/a"]\ncategories = { tests = "off" }\n')
    code, _ = workspace.json(capsys, "check", "--format", "json")
    assert code == 0
    assert pytest_calls_by_scope(workspace) == [".", "packages/b"]


# findings of that category whose file lies in `packages/a` are dropped from the report; other scopes keep the
# repo-wide mode.
def test_category_off_in_scope_drops_findings_in_that_scope(workspace, capsys) -> None:
    workspace.tool("ruff", stdout=ruff_json(A_FILE, B_FILE, ROOT_FILE), exit_code=0)
    append(workspace, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { lint = "off" }\n')
    code, report = workspace.json(capsys, "check", "--format", "json")
    assert code == 1
    assert finding_files(report, "ruff") == [B_FILE, ROOT_FILE]


# `categories = { tests = "required" }` on a scope that has no test files makes `pyrepnix check` exit 2 and lists
# `tests@packages/a` under `summary.missingRequired` in JSON
def test_required_on_scope_without_tests_exits_2_and_lists_it(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("rootproj", "\n[tool.uv.workspace]\nmembers = ['packages/*']\n"))
    repo.write("src/rootproj/__init__.py", "X = 1\n")
    repo.write("tests/test_root.py", "def test_ok():\n    assert True\n")
    add_member(repo, "packages/a", "pkg-a", tests=False)
    install_tools(repo)
    append(repo, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { tests = "required" }\n')
    code, report = repo.json(capsys, "check", "--format", "json")
    assert code == 2
    assert report["summary"]["missingRequired"] == ["tests@packages/a"]


# (text: `✘ Tests is required in packages/a but has no active provider. Run `pyrepnix audit`.`).
def test_required_on_scope_without_tests_text_message(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("rootproj", "\n[tool.uv.workspace]\nmembers = ['packages/*']\n"))
    repo.write("src/rootproj/__init__.py", "X = 1\n")
    repo.write("tests/test_root.py", "def test_ok():\n    assert True\n")
    add_member(repo, "packages/a", "pkg-a", tests=False)
    install_tools(repo)
    append(repo, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { tests = "required" }\n')
    code, out, _ = repo.run(capsys, "check")
    assert code == 2
    assert "✘ Tests is required in packages/a but has no active provider. Run `pyrepnix audit`." in out


# A category that is `off` repo-wide but `optional` or `required` in a scope runs its provider, and keeps only the
# findings in that scope (pytest: only in that scope).
@pytest.mark.parametrize("mode", ["optional", "required"])
def test_pytest_off_repo_wide_runs_only_in_scope_with_override(workspace, capsys, mode) -> None:
    append(
        workspace,
        "pyproject.toml",
        f'\n[tool.pyrepnix.categories]\ntests = "off"\n\n[tool.pyrepnix.scopes."packages/b"]\n'
        f'categories = {{ tests = "{mode}" }}\n',
    )
    code, report = workspace.json(capsys, "check", "--format", "json")
    assert code == 0
    assert pytest_calls_by_scope(workspace) == ["packages/b"]
    assert [r.get("scope") for r in results(report, "pytest")] == ["packages/b"]


def test_lint_off_repo_wide_keeps_only_findings_in_scope_with_override(workspace, capsys) -> None:
    workspace.tool("ruff", stdout=ruff_json(A_FILE, B_FILE, ROOT_FILE), exit_code=0)
    append(
        workspace,
        "pyproject.toml",
        '\n[tool.pyrepnix.categories]\nlint = "off"\n\n[tool.pyrepnix.scopes."packages/b"]\n'
        'categories = { lint = "optional" }\n',
    )
    code, report = workspace.json(capsys, "check", "--format", "json")
    assert code == 1
    assert finding_files(report, "ruff") == [B_FILE]


# An unknown scope path (`scopes."packages/c"` when no such scope was detected) exits 2 with
# `pyrepnix: invalid configuration: Unknown scope 'packages/c'.` followed by ` Did you mean 'packages/a'?` when one
# is close.
def test_unknown_scope_exits_2_with_suggestion(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("rootproj", "\n[tool.uv.workspace]\nmembers = ['packages/*']\n"))
    add_member(repo, "packages/a", "pkg-a")
    install_tools(repo)
    append(repo, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/c"]\ncategories = { tests = "off" }\n')
    code, _, err = repo.run(capsys, "check")
    assert code == 2
    assert err.strip() == "pyrepnix: invalid configuration: Unknown scope 'packages/c'. Did you mean 'packages/a'?"
    assert repo.calls("pytest") == []


def test_unknown_scope_without_close_match_has_no_suggestion(workspace, capsys) -> None:
    append(workspace, "pyproject.toml", '\n[tool.pyrepnix.scopes."zzz"]\ncategories = { tests = "off" }\n')
    code, _, err = workspace.run(capsys, "audit")
    assert code == 2
    assert err.strip() == "pyrepnix: invalid configuration: Unknown scope 'zzz'."


# An unknown category, an unknown key inside a scope table, or a mode outside `off`/`optional`/`required` exits 2
# with the same message style as the existing configuration errors.
def test_unknown_category_in_scope_exits_2(workspace, capsys) -> None:
    append(workspace, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { nonsense = "off" }\n')
    code, _, err = workspace.run(capsys, "check")
    assert code == 2
    assert err.startswith("pyrepnix: invalid configuration: Unknown category 'nonsense'.")


def test_unknown_key_in_scope_table_exits_2(workspace, capsys) -> None:
    append(workspace, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\nroles = ["library"]\n')
    code, _, err = workspace.run(capsys, "check")
    assert code == 2
    assert err.startswith("pyrepnix: invalid configuration: Unknown key 'roles'")


def test_bad_mode_in_scope_exits_2(workspace, capsys) -> None:
    append(workspace, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { tests = "maybe" }\n')
    code, _, err = workspace.run(capsys, "check")
    assert code == 2
    assert err.startswith("pyrepnix: invalid configuration: Category 'tests' mode must be one of off, optional")


def test_mode_table_form_is_accepted_in_scope(workspace, capsys) -> None:
    append(
        workspace,
        "pyproject.toml",
        '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { tests = { mode = "off" } }\n',
    )
    code, _ = workspace.json(capsys, "check", "--format", "json")
    assert code == 0
    assert pytest_calls_by_scope(workspace) == [".", "packages/b"]
