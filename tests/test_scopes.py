from __future__ import annotations

import json

from pyrepnix.cli import main
from pyrepnix.repository.detect import detect_repository
from pyrepnix.repository.scopes import Scope, scope_of


def _member(repo, rel: str, name: str, with_tests: bool = False) -> None:
    repo.write(f"{rel}/pyproject.toml", f'[project]\nname = "{name}"\nversion = "1"\n')
    if with_tests:
        repo.write(f"{rel}/tests/test_x.py", "def test_x():\n    assert True\n")


def _workspace(repo, extra: str = 'members = ["packages/*"]') -> None:
    repo.write(
        "pyproject.toml",
        f'[project]\nname = "demo"\nversion = "1"\n\n[tool.uv.workspace]\n{extra}\n',
    )


def _paths(repo) -> list[tuple[str, str, bool]]:
    return [(s.path, s.name, s.has_tests) for s in detect_repository(repo.root).scopes]


def test_uv_workspace_members(repo) -> None:
    _workspace(repo)
    _member(repo, "packages/b", "pkg-b")
    _member(repo, "packages/a", "pkg-a", with_tests=True)
    assert _paths(repo) == [(".", "demo", True), ("packages/a", "pkg-a", True), ("packages/b", "pkg-b", False)]


def test_exclude_removes_member(repo) -> None:
    _workspace(repo, 'members = ["packages/*"]\nexclude = ["packages/b"]')
    _member(repo, "packages/a", "pkg-a")
    _member(repo, "packages/b", "pkg-b")
    assert [p for p, _, _ in _paths(repo)] == [".", "packages/a"]


def test_glob_without_pyproject_or_outside_adds_nothing(repo) -> None:
    _workspace(repo, 'members = ["packages/*", "../outside"]')
    (repo.root / "packages" / "empty").mkdir(parents=True)
    (repo.root.parent / "outside").mkdir(exist_ok=True)
    (repo.root.parent / "outside" / "pyproject.toml").write_text("[project]\nname='o'\n", encoding="utf-8")
    assert [p for p, _, _ in _paths(repo)] == ["."]


def test_bad_members_value_falls_back_with_diagnostic(repo) -> None:
    _workspace(repo, "members = 3")
    _member(repo, "pkg", "pkg")
    ctx = detect_repository(repo.root)
    assert [s.path for s in ctx.scopes] == [".", "pkg"]
    assert "[tool.uv.workspace] members must be a list of strings" in ctx.diagnostics


def test_walk_members_depth_and_hidden(repo) -> None:
    _member(repo, "a", "a")
    _member(repo, "a/b/c", "c")
    _member(repo, "a/b/c/d", "too-deep")
    _member(repo, ".hidden/x", "hidden")
    _member(repo, "node_modules/x", "nm")
    _member(repo, ".venv/x", "venv")
    assert [p for p, _, _ in _paths(repo)] == [".", "a", "a/b/c"]


def test_name_falls_back_to_folder(repo) -> None:
    repo.write("pkg/pyproject.toml", "not = [valid\n")
    assert ("pkg", "pkg", False) in _paths(repo)


def test_root_has_tests_false_when_tests_live_in_members(repo) -> None:
    (repo.root / "tests" / "test_demo.py").unlink()
    _member(repo, "pkg", "pkg", with_tests=True)
    assert _paths(repo) == [(".", "demo", False), ("pkg", "pkg", True)]


def test_scope_of_longest_prefix() -> None:
    scopes = [Scope(".", "r", True), Scope("packages/a", "a", True), Scope("packages/a/sub", "s", True)]
    assert scope_of("packages/a/sub/x.py", scopes) == "packages/a/sub"
    assert scope_of("packages/a/x.py", scopes) == "packages/a"
    assert scope_of("packages/ab/x.py", scopes) == "."
    assert scope_of("setup.py", scopes) == "."
    assert scope_of(None, scopes) is None


def test_audit_json_lists_scopes(repo, capsys) -> None:
    code = main(["--no-color", "-C", str(repo.root), "audit", "--format", "json"])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["scopes"] == [{"path": ".", "name": "demo", "hasTests": True}]


def test_audit_text_lists_scopes(repo, capsys) -> None:
    main(["--no-color", "-C", str(repo.root), "audit"])
    assert "Scopes: . (demo)" in capsys.readouterr().out
