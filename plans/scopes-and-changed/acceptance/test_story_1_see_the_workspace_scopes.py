"""Story 1: See the workspace scopes."""

from __future__ import annotations

from helpers import add_member, project_toml


def scopes_of(repo, capsys) -> list[dict]:
    code, data = repo.json(capsys, "audit", "--format", "json")
    assert code == 0
    assert "scopes" in data, "audit --format json must print a `scopes` array"
    return data["scopes"]


# In a repository whose root `pyproject.toml` has `[tool.uv.workspace] members = ["packages/*"]` and two member
# folders each with a `pyproject.toml`, `pyrepnix audit --format json` prints a `scopes` array with 3 entries:
# `.` first, then the members sorted by path. Each entry has `path`, `name` and `hasTests`.
def test_audit_json_lists_root_then_members_sorted(workspace, capsys) -> None:
    assert scopes_of(workspace, capsys) == [
        {"path": ".", "name": "rootproj", "hasTests": True},
        {"path": "packages/a", "name": "pkg-a", "hasTests": True},
        {"path": "packages/b", "name": "pkg-b", "hasTests": True},
    ]


# `name` (the scope's `project.name`, else its folder name; for `.` the root's `project.name`, else the root
# folder name)
def test_scope_name_falls_back_to_folder_name(make_repo, capsys) -> None:
    repo = make_repo("rootfolder")
    repo.write("pyproject.toml", "[tool.uv.workspace]\nmembers = ['packages/*']\n")
    repo.write("packages/noname/pyproject.toml", "[tool.ruff]\nline-length = 100\n")
    repo.write("packages/noname/src/noname/__init__.py", "X = 1\n")
    scopes = scopes_of(repo, capsys)
    assert [(s["path"], s["name"]) for s in scopes] == [(".", "rootfolder"), ("packages/noname", "noname")]


# `hasTests` (true when a test file lies in the scope and not inside a nested member scope)
def test_has_tests_ignores_tests_of_nested_members(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("rootproj", "\n[tool.uv.workspace]\nmembers = ['packages/*']\n"))
    repo.write("src/rootproj/__init__.py", "X = 1\n")
    add_member(repo, "packages/a", "pkg-a", tests=True)
    add_member(repo, "packages/b", "pkg-b", tests=False)
    by_path = {s["path"]: s["hasTests"] for s in scopes_of(repo, capsys)}
    assert by_path == {".": False, "packages/a": True, "packages/b": False}


# `exclude` globs in `[tool.uv.workspace]` remove members
def test_exclude_globs_remove_members(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write(
        "pyproject.toml",
        project_toml("rootproj", "\n[tool.uv.workspace]\nmembers = ['packages/*']\nexclude = ['packages/b']\n"),
    )
    add_member(repo, "packages/a", "pkg-a")
    add_member(repo, "packages/b", "pkg-b")
    assert [s["path"] for s in scopes_of(repo, capsys)] == [".", "packages/a"]


# a member glob that matches a folder with no `pyproject.toml`, a file, or a path outside the repository root adds
# nothing.
def test_member_globs_matching_nothing_usable_add_no_scope(make_repo, capsys) -> None:
    repo = make_repo("outer/work")
    outside = repo.root.parent / "x"
    outside.mkdir()
    (outside / "pyproject.toml").write_text("[project]\nname = 'outside'\n", encoding="utf-8")
    repo.write(
        "pyproject.toml",
        project_toml(
            "rootproj", "\n[tool.uv.workspace]\nmembers = ['packages/*', '../x', 'nothing/*', 'packages/afile']\n"
        ),
    )
    add_member(repo, "packages/a", "pkg-a")
    repo.write("packages/nopyproject/mod.py", "X = 1\n")
    repo.write("packages/afile", "just a file\n")
    assert [s["path"] for s in scopes_of(repo, capsys)] == [".", "packages/a"]


# With no `[tool.uv.workspace]`, every sub-folder up to 3 levels below the root that holds its own
# `pyproject.toml` is a member, except inside virtualenvs (`.venv`, `venv`, `env`), hidden folders (any path part
# starting with `.`), `node_modules`, `build`, `dist`, `site-packages`, `__pycache__` and `*.egg-info`. A
# `pyproject.toml` 4 levels down is not a member.
def test_nested_pyprojects_up_to_three_levels_are_members(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("rootproj"))
    for rel in ("one", "libs/two", "libs/deep/three", "libs/deep/more/four"):
        repo.write(f"{rel}/pyproject.toml", f"[project]\nname = '{rel.replace('/', '-')}'\n")
    assert [s["path"] for s in scopes_of(repo, capsys)] == [".", "libs/deep/three", "libs/two", "one"]


def test_nested_pyprojects_in_ignored_folders_are_not_members(make_repo, capsys) -> None:
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("rootproj"))
    repo.write("real/pyproject.toml", "[project]\nname = 'real'\n")
    ignored = (
        "venv/pkg",
        "env/pkg",
        "node_modules/pkg",
        "build/pkg",
        "dist/pkg",
        "lib/site-packages/pkg",
        "__pycache__/pkg",
        "thing.egg-info/pkg",
        ".hidden/pkg",
        "real/.cache/pkg",
    )
    for rel in ignored:
        repo.write(f"{rel}/pyproject.toml", "[project]\nname = 'ignored'\n")
    repo.write(".venv/lib/pkg/pyproject.toml", "[project]\nname = 'ignored'\n")
    assert [s["path"] for s in scopes_of(repo, capsys)] == [".", "real"]


# `pyrepnix audit` (text) prints a `Scopes:` line listing each scope path with its name.
def test_audit_text_prints_scopes_line_after_roles(workspace, capsys) -> None:
    code, out, _ = workspace.run(capsys, "audit")
    assert code == 0
    lines = out.splitlines()
    assert "Scopes: . (rootproj), packages/a (pkg-a), packages/b (pkg-b)" in lines
    roles = [i for i, line in enumerate(lines) if line.startswith("Roles")]
    assert roles and lines.index("Scopes: . (rootproj), packages/a (pkg-a), packages/b (pkg-b)") == roles[0] + 1


# A single-package repository lists exactly one scope `{"path": ".", ...}`; every other part of its audit output is
# unchanged.
def test_single_package_lists_exactly_one_scope(single, capsys) -> None:
    code, data = single.json(capsys, "audit", "--format", "json")
    assert code == 0
    assert data["scopes"] == [{"path": ".", "name": "solo", "hasTests": True}]
    assert set(data) == {"schemaVersion", "repository", "categories", "scopes"}
    assert set(data["repository"]) == {
        "root",
        "envManager",
        "envManagerEvidence",
        "roles",
        "frameworks",
        "pythonFiles",
        "testFiles",
        "ci",
        "diagnostics",
    }
    code, out, _ = single.run(capsys, "audit")
    assert "Scopes: . (solo)" in out.splitlines()
