"""Story 4: Check only what changed."""

from __future__ import annotations

import pytest
from helpers import FILE_LEVEL, commands, file_args, pytest_calls_by_scope, results, ruff_json, tool_calls

A_CORE = "packages/a/src/pkg_a/core.py"
B_CORE = "packages/b/src/pkg_b/core.py"


def touch(repo, rel: str, text: str = "# edited\n") -> None:
    path = repo.root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(text)


def committed(workspace):
    """The workspace, committed, with log lines from setup cleared."""
    workspace.write(".gitignore", ".venv/\n__pycache__/\nignored_by_git.py\n")
    workspace.git_init()
    return workspace


def changed_run(repo, capsys, *extra: str) -> tuple[int, dict]:
    repo.log.unlink(missing_ok=True)
    return repo.json(capsys, "check", "--changed", *extra, "--format", "json")


# Changed files are the union of unstaged, staged and untracked (not ignored) files in the git work tree
def test_changed_files_are_unstaged_staged_and_untracked_not_ignored(workspace, capsys) -> None:
    repo = committed(workspace)
    touch(repo, A_CORE)  # unstaged
    touch(repo, B_CORE)
    repo.git("add", B_CORE)  # staged
    repo.write("packages/a/src/pkg_a/fresh.py", "X = 1\n")  # untracked
    repo.write("ignored_by_git.py", "X = 1\n")  # untracked and ignored
    repo.write("untouched_dir/readme_not_python.txt", "hello\n")
    code, _ = changed_run(repo, capsys)
    assert code == 0
    [check] = tool_calls(repo, "ruff", "check")
    assert sorted(file_args(check)) == sorted([A_CORE, B_CORE, "packages/a/src/pkg_a/fresh.py"])
    assert "." not in check


# with `BASE`, also the files changed in `BASE...HEAD`.
@pytest.mark.parametrize("spelling", ["equals", "separate"])
def test_base_adds_files_changed_since_the_merge_base(workspace, capsys, spelling) -> None:
    repo = committed(workspace)
    repo.git("tag", "base")
    touch(repo, B_CORE)
    repo.git("commit", "-q", "-am", "change b")
    touch(repo, A_CORE)  # unstaged on top of the commit
    args = ["--changed=base"] if spelling == "equals" else ["--changed", "base"]
    repo.log.unlink(missing_ok=True)
    code, _ = repo.json(capsys, "check", *args, "--format", "json")
    assert code == 0
    [check] = tool_calls(repo, "ruff", "check")
    assert sorted(file_args(check)) == [A_CORE, B_CORE]
    # without BASE the committed change is not part of the run
    repo.log.unlink(missing_ok=True)
    repo.json(capsys, "check", "--changed", "--format", "json")
    [check] = tool_calls(repo, "ruff", "check")
    assert file_args(check) == [A_CORE]


# Only files that exist and that pyrepnix's own file walk sees (not under `.venv`, `.git`, `build` and the rest)
# count.
def test_files_the_walk_does_not_see_are_not_passed(workspace, capsys) -> None:
    workspace.write(".gitignore", "__pycache__/\n")  # .venv is no longer ignored by git
    workspace.git_init()
    workspace.write("build/generated.py", "X = 1\n")
    workspace.write(".venv/lib/site.py", "X = 1\n")
    workspace.write("node_modules/pkg/index.py", "X = 1\n")
    touch(workspace, A_CORE)
    code, _ = changed_run(workspace, capsys)
    assert code == 0
    for tool in ("ruff", "black", "isort", "bandit", "codespell"):
        [call] = tool_calls(workspace, tool)[:1]
        files = file_args(call)
        assert A_CORE in files
        assert not [f for f in files if f.startswith(("build/", ".venv", "node_modules"))], (tool, files)


# A changed file was deleted: Not passed to any provider
def test_deleted_file_is_not_passed_to_any_provider(workspace, capsys) -> None:
    repo = committed(workspace)
    (repo.root / A_CORE).unlink()
    touch(repo, B_CORE)
    code, _ = changed_run(repo, capsys)
    assert code == 0
    for tool in ("ruff", "black", "isort", "bandit", "codespell"):
        for call in tool_calls(repo, tool):
            assert A_CORE not in call
    [check] = tool_calls(repo, "ruff", "check")
    assert file_args(check) == [B_CORE]


# Ruff, Ruff formatter, Black and isort get the changed `.py`/`.pyi` files in place of `.`; Bandit gets the changed
# `.py` files that are not test files; codespell gets every changed file. Ruff and Ruff formatter also get
# `--force-exclude` and isort `--filter-files`. The result's `command` shows the exact files.
def test_each_file_level_provider_gets_its_files(workspace, capsys) -> None:
    repo = committed(workspace)
    touch(repo, A_CORE)
    touch(repo, "packages/a/tests/test_pkg_a.py")
    repo.write("packages/a/src/pkg_a/stubs.pyi", "X: int\n")
    repo.write("packages/a/NOTES.md", "notes\n")
    test_file = "packages/a/tests/test_pkg_a.py"
    stub = "packages/a/src/pkg_a/stubs.pyi"
    notes = "packages/a/NOTES.md"
    code, report = changed_run(repo, capsys)
    assert code == 0

    [check] = tool_calls(repo, "ruff", "check")
    assert sorted(file_args(check)) == sorted([A_CORE, test_file, stub]) and "--force-exclude" in check
    [fmt] = tool_calls(repo, "ruff", "format")
    assert sorted(file_args(fmt)) == sorted([A_CORE, test_file, stub]) and "--force-exclude" in fmt
    [black] = tool_calls(repo, "black")
    assert sorted(file_args(black)) == sorted([A_CORE, test_file, stub])
    [isort] = tool_calls(repo, "isort")
    assert sorted(file_args(isort)) == sorted([A_CORE, test_file, stub]) and "--filter-files" in isort
    [bandit] = tool_calls(repo, "bandit")
    assert file_args(bandit) == [A_CORE]
    [spell] = tool_calls(repo, "codespell")
    assert sorted(file_args(spell)) == sorted([A_CORE, test_file, stub, notes])

    by_provider = {r["provider"]: r for r in report["results"] if r["provider"] in FILE_LEVEL}
    assert A_CORE in by_provider["ruff"]["command"] and "." not in by_provider["ruff"]["command"]
    assert by_provider["bandit"]["command"][-1] == A_CORE
    assert notes in by_provider["codespell"]["command"]


# A file-level provider with no matching changed file does not run: its result has `"status": "skipped"` and a
# message saying no changed file matches it, and text output shows `skipped` with that message.
def test_provider_without_matching_changed_file_is_skipped(workspace, capsys) -> None:
    repo = committed(workspace)
    repo.write("packages/a/NOTES.md", "notes\n")
    code, report = changed_run(repo, capsys)
    assert code == 0
    for provider in ("ruff", "ruff-format", "black", "isort", "bandit"):
        [result] = results(report, provider)
        assert result["status"] == "skipped", provider
        assert "no changed file" in result["message"].lower(), provider
    assert [r["status"] for r in results(report, "codespell")] == ["pass"]
    assert tool_calls(repo, "ruff") == [] and tool_calls(repo, "black") == [] and tool_calls(repo, "bandit") == []


def test_text_output_shows_skipped_with_message(workspace, capsys) -> None:
    repo = committed(workspace)
    repo.write("packages/a/NOTES.md", "notes\n")
    code, out, _ = repo.run(capsys, "check", "--changed")
    assert code == 0
    ruff_line = next(line for line in out.splitlines() if "Ruff" in line and "skipped" in line)
    assert "skipped" in ruff_line
    assert "no changed file" in out.lower()


# pytest runs only in affected scopes: `.` always, plus every member scope holding a changed file.
def test_pytest_runs_in_root_and_changed_member_only(workspace, capsys) -> None:
    repo = committed(workspace)
    touch(repo, A_CORE)
    code, report = changed_run(repo, capsys)
    assert code == 0
    assert pytest_calls_by_scope(repo) == [".", "packages/a"]
    assert sorted(r.get("scope", "<none>") for r in results(report, "pytest")) == [".", "packages/a"]


# `--changed` with no changes at all: File-level providers skipped, pytest in `.` only, whole-program providers run.
def test_no_changes_skips_file_level_and_runs_pytest_in_root_only(workspace, capsys) -> None:
    repo = committed(workspace)
    code, report = changed_run(repo, capsys)
    assert code == 0
    for provider in FILE_LEVEL:
        assert [r["status"] for r in results(report, provider)] == ["skipped"], provider
    assert pytest_calls_by_scope(repo) == ["."]
    assert [r["status"] for r in results(report, "mypy")] == ["pass"]
    assert len(repo.calls("mypy")) == 1


# When any root config file changed (`pyproject.toml`, `uv.lock`, ...), every scope is affected, and the file-level
# providers above run on `.` exactly as without `--changed` (none is skipped).
ROOT_CONFIG_FILES = [
    "pyproject.toml",
    "uv.lock",
    "poetry.lock",
    "pdm.lock",
    "setup.cfg",
    "tox.ini",
    "ruff.toml",
    ".ruff.toml",
    "mypy.ini",
    "pyrepnix.toml",
    ".pre-commit-config.yaml",
]


@pytest.mark.parametrize("config_file", ROOT_CONFIG_FILES)
def test_root_config_change_affects_every_scope_and_runs_everything(workspace, capsys, config_file) -> None:
    repo = committed(workspace)
    if config_file == "pyproject.toml":
        touch(repo, config_file, "\n# edited\n")
    else:
        repo.write(config_file, "# config\n")
    workspace.log.unlink(missing_ok=True)
    _, plain = repo.json(capsys, "check", "--format", "json")
    # Independent Ruff lint and format processes can log in either order.
    # Compare the exact arguments and invocation counts of both runs.
    tools = ("ruff", "black", "isort", "bandit", "codespell")
    plain_calls = {t: sorted(tool_calls(repo, t)) for t in tools}
    code, changed = changed_run(repo, capsys)
    assert code == 0
    assert pytest_calls_by_scope(repo) == [".", "packages/a", "packages/b"]
    assert all(r["status"] != "skipped" for r in changed["results"])
    assert commands(changed) == commands(plain)
    assert {t: sorted(tool_calls(repo, t)) for t in tools} == plain_calls


def test_member_config_change_is_not_a_root_config_change(workspace, capsys) -> None:
    repo = committed(workspace)
    touch(repo, "packages/a/pyproject.toml", "\n# edited\n")
    code, report = changed_run(repo, capsys)
    assert code == 0
    assert pytest_calls_by_scope(repo) == [".", "packages/a"]
    assert [r["status"] for r in results(report, "ruff")] == ["skipped"]


# Whole-program providers (mypy, pip-audit, deptry, vulture, coverage and every provider not named above) run
# exactly as without `--changed`.
def test_whole_program_providers_run_as_without_changed(workspace, capsys) -> None:
    repo = committed(workspace)
    touch(repo, A_CORE)
    _, plain = repo.json(capsys, "check", "--format", "json")
    _, changed = changed_run(repo, capsys)

    def pick(report: dict) -> list[tuple]:
        return [c for c in commands(report) if c[0] in ("mypy", "release-metadata")]

    assert pick(changed) == pick(plain)
    assert "mypy" in [c[0] for c in pick(changed)]
    assert len(repo.calls("mypy")) == 1
    assert [r["status"] for r in results(changed, "ruff")] == ["pass"]  # a file-level provider did get its file


# Baseline reading and fail-on rules are unchanged.
def test_baseline_is_still_read_with_changed(workspace, capsys) -> None:
    repo = committed(workspace)
    repo.tool("ruff", stdout=ruff_json(A_CORE))
    assert repo.run(capsys, "check", "--write-baseline")[0] == 0
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "baseline")
    touch(repo, A_CORE)
    code, report = changed_run(repo, capsys)
    assert code == 0
    assert report["summary"]["existingFindings"] == 1 and report["summary"]["newFindings"] == 0
    assert [tool_calls(repo, "ruff", "check")[0][-1]] == [A_CORE]


# Outside a git work tree, ... `check --changed` prints `pyrepnix: ...` on stderr and exits 2 without running any
# provider.
def test_outside_a_git_work_tree_exits_2(single, capsys) -> None:
    code, _, err = single.run(capsys, "check", "--changed")
    assert code == 2
    assert err.startswith("pyrepnix: ")
    assert single.calls("pytest") == [] and single.calls("ruff") == []


# when git cannot be started
def test_git_cannot_be_started_exits_2(single, capsys, monkeypatch) -> None:
    single.git_init()
    monkeypatch.setenv("PATH", "/nonexistent")
    code, _, err = single.run(capsys, "check", "--changed")
    assert code == 2
    assert err.startswith("pyrepnix: ")
    assert single.calls("pytest") == [] and single.calls("ruff") == []


# when `BASE` starts with `-`
def test_base_starting_with_a_dash_exits_2(single, capsys) -> None:
    single.git_init()
    code, _, err = single.run(capsys, "check", "--changed=--output=evil")
    assert code == 2
    assert err.startswith("pyrepnix: ")
    assert single.calls("pytest") == [] and single.calls("ruff") == []
    assert not (single.root / "evil").exists()


# or when `BASE` is not a valid commit
def test_base_that_is_not_a_commit_exits_2(single, capsys) -> None:
    single.git_init()
    code, _, err = single.run(capsys, "check", "--changed", "no-such-ref")
    assert code == 2
    assert err.startswith("pyrepnix: ") and "no-such-ref" in err
    assert single.calls("pytest") == [] and single.calls("ruff") == []


# `--changed` with `--write-baseline` or `--prune-baseline` is a usage error (exit 2) and writes nothing.
@pytest.mark.parametrize("flag", ["--write-baseline", "--prune-baseline"])
def test_changed_with_baseline_writing_is_a_usage_error(workspace, capsys, flag) -> None:
    repo = committed(workspace)
    repo.tool("ruff", stdout=ruff_json(A_CORE))
    assert repo.run(capsys, "check", "--write-baseline")[0] == 0
    assert repo.run(capsys, "check", "--changed")[0] == 0  # --changed alone is accepted
    baseline = repo.root / ".pyrepnix-baseline.json"
    before = baseline.read_bytes()
    touch(repo, A_CORE)
    repo.log.unlink(missing_ok=True)
    code, _, err = repo.run(capsys, "check", "--changed", flag)
    assert code == 2
    assert err.strip() != ""
    assert baseline.read_bytes() == before
    assert repo.calls("ruff") == [] and repo.calls("pytest") == []


def test_changed_with_write_baseline_writes_no_file(workspace, capsys) -> None:
    repo = committed(workspace)
    touch(repo, A_CORE)
    assert repo.run(capsys, "check", "--changed")[0] == 0  # --changed alone is accepted
    code, _, _ = repo.run(capsys, "check", "--changed", "--write-baseline")
    assert code == 2
    assert not (repo.root / ".pyrepnix-baseline.json").exists()


# --- edge cases of Story 4 -------------------------------------------------------------------


# `check --changed lint`: argparse reads `lint` as BASE; not a commit -> exit 2 naming it.
def test_changed_lint_reads_lint_as_base_and_exits_2(single, capsys) -> None:
    single.git_init()
    code, _, err = single.run(capsys, "check", "--changed", "lint")
    assert code == 2
    assert "lint" in err and err.startswith("pyrepnix: ")
    assert single.calls("ruff") == []


# A changed path with spaces, quotes or non-ASCII characters: passed as one argv item, never through a shell.
def test_unusual_file_names_are_passed_as_one_argument(workspace, capsys) -> None:
    repo = committed(workspace)
    odd = "packages/a/src/pkg_a/my file 'q' \"d\" é$x.py"
    repo.write(odd, "X = 1\n")
    code, _ = changed_run(repo, capsys)
    assert code == 0
    [check] = tool_calls(repo, "ruff", "check")
    assert file_args(check) == [odd]


# Root is a sub-folder of the git work tree: Paths come relative to the root, changes outside it are ignored.
def test_root_in_a_subfolder_of_the_work_tree(workspace, capsys) -> None:
    outer = workspace.root.parent
    (outer / "outside.py").write_text("X = 1\n", encoding="utf-8")
    workspace.git_init(at=outer)
    touch(workspace, A_CORE)
    (outer / "outside.py").write_text("X = 2\n", encoding="utf-8")
    (outer / "outside_untracked.py").write_text("X = 1\n", encoding="utf-8")
    code, _ = changed_run(workspace, capsys)
    assert code == 0
    [check] = tool_calls(workspace, "ruff", "check")
    assert file_args(check) == [A_CORE]
    assert pytest_calls_by_scope(workspace) == [".", "packages/a"]


# A fresh repository with no commit yet: Unstaged, staged and untracked files still work; a BASE is invalid -> exit 2.
def test_fresh_repository_without_a_commit(single, capsys) -> None:
    single.git_init(commit=False)
    single.git("add", "pyproject.toml", "src/solo/core.py")  # staged; the rest stays untracked
    code, report = changed_run(single, capsys)
    assert code == 0
    [check] = tool_calls(single, "ruff", "check")
    # pyproject.toml (staged) is a changed root config file, so ruff runs on `.` as without --changed.
    assert file_args(check) == ["."]
    assert report["summary"]["exitCode"] == 0
    single.log.unlink(missing_ok=True)
    code, _, err = single.run(capsys, "check", "--changed", "HEAD")
    assert code == 2 and err.startswith("pyrepnix: ")
    assert single.calls("pytest") == []


# Ruff/Ruff formatter configured with `exclude`, a changed file is excluded: `--force-exclude` keeps it excluded.
def test_ruff_gets_force_exclude_so_configured_excludes_still_apply(workspace, capsys) -> None:
    repo = committed(workspace)
    touch(repo, A_CORE)
    changed_run(repo, capsys)
    assert "--force-exclude" in tool_calls(repo, "ruff", "check")[0]
    assert "--force-exclude" in tool_calls(repo, "ruff", "format")[0]
    assert "--filter-files" in tool_calls(repo, "isort")[0]
    assert tool_calls(repo, "black") == [["--check", A_CORE]]  # Black takes force-exclude from its own config
