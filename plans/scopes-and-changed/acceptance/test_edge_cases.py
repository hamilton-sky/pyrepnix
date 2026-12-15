"""Edge cases table of the scopes-and-changed spec (cases that belong to a story are tested in its file)."""

from __future__ import annotations

from helpers import add_member, append, install_tools, project_toml, pytest_calls_by_scope, results, ruff_json

A_FILE = "packages/a/src/pkg_a/core.py"
ROOT_FILE = "src/rootproj/__init__.py"


def audit(repo, capsys) -> dict:
    code, data = repo.json(capsys, "audit", "--format", "json")
    assert code == 0
    return data


# `members` is not a list of strings: Workspace ignored, falls back to the nested `pyproject.toml` walk; a
# diagnostic is added to the audit
def test_members_not_a_list_of_strings_falls_back_with_a_diagnostic(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("rootproj", "\n[tool.uv.workspace]\nmembers = 'packages/*'\n"))
    add_member(repo, "packages/a", "pkg-a")
    add_member(repo, "packages/b", "pkg-b")
    data = audit(repo, capsys)
    assert [s["path"] for s in data["scopes"]] == [".", "packages/a", "packages/b"]
    assert data["repository"]["diagnostics"], "a diagnostic about the workspace members is expected"


# A member `pyproject.toml` that does not parse: Scope still listed with its folder name
def test_member_pyproject_that_does_not_parse_is_listed_by_folder_name(workspace, capsys) -> None:
    workspace.write("packages/a/pyproject.toml", "this is [not valid toml\n")
    data = audit(workspace, capsys)
    assert {s["path"]: s["name"] for s in data["scopes"]} == {".": "rootproj", "packages/a": "a", "packages/b": "pkg-b"}


# Nested member inside a member: The longest matching scope path owns a file; the outer scope's pytest run ignores
# the inner one
def _nested(make_repo):
    repo = make_repo()
    repo.write(
        "pyproject.toml",
        project_toml("rootproj", "\n[tool.uv.workspace]\nmembers = ['packages/*', 'packages/a/inner']\n"),
    )
    repo.write("src/rootproj/__init__.py", "X = 1\n")
    add_member(repo, "packages/a", "pkg-a")
    add_member(repo, "packages/a/inner", "pkg-inner")
    install_tools(repo)
    return repo


def test_nested_member_owns_its_files(make_repo, capsys) -> None:
    repo = _nested(make_repo)
    inner_file = "packages/a/inner/src/pkg_inner/core.py"
    repo.tool("ruff", stdout=ruff_json(inner_file, A_FILE))
    data = audit(repo, capsys)
    assert [s["path"] for s in data["scopes"]] == [".", "packages/a", "packages/a/inner"]
    _, report = repo.json(capsys, "check", "--format", "json")
    scopes = {f["file"]: f.get("scope") for r in results(report, "ruff") for f in r["findings"]}
    assert scopes == {inner_file: "packages/a/inner", A_FILE: "packages/a"}


def test_outer_scope_pytest_run_ignores_the_inner_member(make_repo, capsys) -> None:
    repo = _nested(make_repo)
    repo.json(capsys, "check", "--format", "json")
    assert pytest_calls_by_scope(repo) == [".", "packages/a", "packages/a/inner"]
    by_cwd = {c["cwd"]: c["argv"] for c in repo.calls("pytest")}
    ignores = [a for a in by_cwd["packages/a"] if a.startswith("--ignore=")]
    assert len(ignores) == 1 and ignores[0].endswith("inner")
    assert not [a for a in by_cwd["packages/a/inner"] if a.startswith("--ignore")]
    assert {"--ignore=packages/a"} <= set(by_cwd["."])


# `scopes."."` in config: Allowed: overrides modes for files owned by the root scope only
def test_scope_dot_overrides_modes_for_root_owned_files_only(workspace, capsys) -> None:
    workspace.tool("ruff", stdout=ruff_json(ROOT_FILE, A_FILE))
    append(workspace, "pyproject.toml", '\n[tool.pyrepnix.scopes."."]\ncategories = { lint = "off" }\n')
    code, report = workspace.json(capsys, "check", "--format", "json")
    assert code == 1
    files = [f["file"] for r in results(report, "ruff") for f in r["findings"]]
    assert files == [A_FILE]


# Scope table in a single-package repository naming `packages/a`: Config error, exit 2, unknown scope
def test_scope_table_in_single_package_repository_is_unknown_scope(single, capsys) -> None:
    append(single, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { tests = "off" }\n')
    code, _, err = single.run(capsys, "check")
    assert code == 2
    assert err.startswith("pyrepnix: invalid configuration: Unknown scope 'packages/a'.")
    assert single.calls("pytest") == []


# Root pytest run in a workspace collects no tests (all tests live in members): Root has `hasTests` false, so no
# root pytest task
def test_root_without_tests_has_no_pytest_run(workspace, capsys) -> None:
    (workspace.root / "tests" / "test_root.py").unlink()
    data = audit(workspace, capsys)
    assert {s["path"]: s["hasTests"] for s in data["scopes"]} == {".": False, "packages/a": True, "packages/b": True}
    _, report = workspace.json(capsys, "check", "--format", "json")
    assert pytest_calls_by_scope(workspace) == ["packages/a", "packages/b"]
    assert sorted(r.get("scope", "<none>") for r in results(report, "pytest")) == ["packages/a", "packages/b"]


# pytest prints a node id already relative to the repository root: Kept as is; only a path that exists under the
# scope folder is prefixed
def test_node_id_already_relative_to_repository_root_is_kept(workspace, capsys) -> None:
    out = "FAILED packages/a/tests/test_pkg_a.py::test_ok - assert False\n"
    workspace.tool("pytest", by_cwd={"packages/a": (out, 1)})
    code, report = workspace.json(capsys, "check", "--format", "json")
    assert code == 1
    [finding] = [f for r in results(report, "pytest") for f in r["findings"]]
    assert finding["file"] == "packages/a/tests/test_pkg_a.py"
    assert finding["scope"] == "packages/a"


# `tests = "required"` repo-wide and a member with no tests: Not a gap: repo-wide required is satisfied by the active
# provider as today; only a scope-level `required` asks the scope itself
def test_repo_wide_required_tests_is_not_a_gap_for_a_member_without_tests(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write(
        "pyproject.toml",
        project_toml(
            "rootproj",
            "\n[tool.uv.workspace]\nmembers = ['packages/*']\n\n[tool.pyrepnix.categories]\ntests = 'required'\n",
        ),
    )
    repo.write("README.md", "# root\n")
    repo.write("CHANGELOG.md", "# Changelog\n")
    repo.write("src/rootproj/__init__.py", "X = 1\n")
    repo.write("tests/test_root.py", "def test_ok():\n    assert True\n")
    add_member(repo, "packages/a", "pkg-a", tests=True)
    add_member(repo, "packages/b", "pkg-b", tests=False)
    install_tools(repo)
    code, report = repo.json(capsys, "check", "--format", "json")
    assert code == 0
    assert report["summary"]["missingRequired"] == []
    assert sorted(r.get("scope", "<none>") for r in results(report, "pytest")) == [".", "packages/a"]
