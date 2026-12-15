"""Goal and the bar: a fixture uv workspace with two members."""

from __future__ import annotations

from helpers import file_args, pytest_calls_by_scope, results, tool_calls

EDITED = "packages/a/src/pkg_a/core.py"


# on a fixture uv workspace with two members, `pyrepnix audit --format json` lists 3 scopes, and after editing one
# `.py` file in one member, `pyrepnix check --changed --format json` runs ruff on only that file and pytest only in
# that member
def test_bar_workspace_audit_lists_three_scopes_and_changed_runs_only_the_edited_member(workspace, capsys) -> None:
    (workspace.root / "tests" / "test_root.py").unlink()  # the root holds no tests: all of them live in the members
    code, audit = workspace.json(capsys, "audit", "--format", "json")
    assert code == 0
    assert [s["path"] for s in audit["scopes"]] == [".", "packages/a", "packages/b"]

    workspace.git_init()
    with (workspace.root / EDITED).open("a", encoding="utf-8") as fh:
        fh.write("# edited\n")
    workspace.log.unlink(missing_ok=True)
    code, report = workspace.json(capsys, "check", "--changed", "--format", "json")
    assert code == 0
    [check] = tool_calls(workspace, "ruff", "check")
    assert file_args(check) == [EDITED]
    assert pytest_calls_by_scope(workspace) == ["packages/a"]
    assert [r.get("scope") for r in results(report, "pytest")] == ["packages/a"]
