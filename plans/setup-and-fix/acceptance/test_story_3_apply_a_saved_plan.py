"""Story 3: Apply a saved plan."""

from __future__ import annotations

import json

import pytest
from setup_fix_support import parse_plan

MARKER = "# Added by pyrepnix setup"


@pytest.fixture
def saved(cli, repo):
    """Makes a uv repository with a fake `uv` and the plan it produced, saved outside the repository."""

    def make():
        repo.tool("uv", installs=True)
        plan = parse_plan(cli(repo.root, "setup", "--plan", "--format", "json"))
        path = repo.log.parent / "plan.json"
        path.write_text(json.dumps(plan), encoding="utf-8")
        return repo, plan, path

    return make


def save(path, plan):
    path.write_text(json.dumps(plan), encoding="utf-8")


# - [ ] `pyrepnix setup --plan --format json > plan.json` then `pyrepnix setup --apply-plan plan.json --yes`
#   applies it and exits 0.
def test_a_saved_plan_is_applied(cli, saved):
    repo, plan, path = saved()
    old = repo.read("pyproject.toml")
    result = cli(repo.root, "setup", "--apply-plan", str(path), "--yes")
    assert result.code == 0, result.text
    new = repo.read("pyproject.toml")
    assert new.startswith(old)
    assert MARKER in new.decode()
    (call,) = repo.calls("uv")
    assert call["argv"] == plan["install"]["argv"][1:]


# - [ ] If `pyproject.toml` (or an environment-manager file the plan recorded) changed after the plan was made,
#   `--apply-plan` changes nothing, names the changed file and exits 2.
@pytest.mark.parametrize("changed", ["pyproject.toml", "uv.lock"])
def test_a_file_changed_after_the_plan_was_made_stops_the_apply_and_is_named(cli, saved, changed):
    repo, _, path = saved()
    repo.write(changed, repo.read(changed).decode() + "\n# edited after the plan\n")
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--apply-plan", str(path), "--yes")
    assert result.code == 2
    assert changed in result.err
    assert repo.snapshot() == before
    assert repo.calls("uv") == []


# - [ ] A file that is missing, not JSON, not a pyrepnix setup plan, of another schema version, or made for another
#   repository root, exits 2 and changes nothing.
def _expect_refused(cli, repo, path):
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--apply-plan", str(path), "--yes")
    assert result.code == 2
    assert "plan" in result.err.lower()
    assert repo.snapshot() == before
    assert repo.calls("uv") == []


def test_a_missing_plan_file_is_refused(cli, saved):
    repo, _, path = saved()
    _expect_refused(cli, repo, path.with_name("does-not-exist.json"))


def test_a_plan_file_that_is_not_json_is_refused(cli, saved):
    repo, _, path = saved()
    path.write_text("this is { not json", encoding="utf-8")
    _expect_refused(cli, repo, path)


def test_a_json_file_that_is_not_a_setup_plan_is_refused(cli, saved):
    repo, plan, path = saved()
    save(path, {**plan, "kind": "pyrepnix-something-else"})
    _expect_refused(cli, repo, path)
    save(path, ["not", "an", "object"])
    _expect_refused(cli, repo, path)


def test_a_plan_of_another_schema_version_is_refused(cli, saved):
    repo, plan, path = saved()
    save(path, {**plan, "schemaVersion": 2})
    _expect_refused(cli, repo, path)


def test_a_plan_made_for_another_repository_root_is_refused(cli, saved):
    repo, plan, path = saved()
    save(path, {**plan, "root": str(repo.root.parent / "another-repository")})
    _expect_refused(cli, repo, path)


# - [ ] The commands run come from the plan recomputed now, never from the file: if the recomputed plan differs from
#   the saved one (for example a tool was installed in between), it exits 2 and changes nothing.
def test_a_tool_installed_after_the_plan_was_made_makes_the_plan_stale(cli, saved):
    repo, _, path = saved()
    repo.tool("mypy")
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--apply-plan", str(path), "--yes")
    assert result.code == 2
    assert repo.snapshot() == before
    assert repo.calls("uv") == []


def test_a_plan_file_carrying_another_command_never_runs_it(cli, saved):
    repo, plan, path = saved()
    marker = repo.log.parent / "planted-command-ran"
    planted = ["python3", "-c", f"open({str(marker)!r}, 'w').close()"]
    save(path, {**plan, "install": {"argv": planted, "manual": None}})
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--apply-plan", str(path), "--yes")
    assert result.code == 2
    assert not marker.exists()
    assert repo.snapshot() == before
    assert repo.calls("uv") == []


def test_a_plan_file_with_extra_packages_never_installs_them(cli, saved):
    repo, plan, path = saved()
    argv = [*plan["install"]["argv"], "evil-package"]
    save(path, {**plan, "packages": [*plan["packages"], "evil-package"], "install": {"argv": argv, "manual": None}})
    result = cli(repo.root, "setup", "--apply-plan", str(path), "--yes")
    assert result.code == 2
    assert all("evil-package" not in call["argv"] for call in repo.calls())


# - [ ] The confirmation rules of Story 2 apply (`--yes` off a terminal).
def test_apply_plan_without_a_terminal_and_without_yes_changes_nothing_and_asks_for_yes(cli, saved):
    repo, _, path = saved()
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--apply-plan", str(path))
    assert result.code == 2
    assert "--yes" in result.text
    assert repo.snapshot() == before
    assert repo.calls("uv") == []


def test_apply_plan_on_a_terminal_asks_and_applies_on_yes(cli, saved):
    repo, _, path = saved()
    result = cli(repo.root, "setup", "--apply-plan", str(path), terminal="y")
    assert result.code == 0, result.text
    assert "Apply this plan? [y/N]" in result.text
    assert MARKER in repo.read("pyproject.toml").decode()


def test_apply_plan_on_a_terminal_declined_changes_nothing_and_exits_1(cli, saved):
    repo, _, path = saved()
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--apply-plan", str(path), terminal="n")
    assert result.code == 1
    assert repo.snapshot() == before
    assert repo.calls("uv") == []


# Interfaces: `--apply-plan` cannot be combined with `--plan` or `--select` (argparse error, exit 2).
# `--format` is only accepted with `--plan`.
def test_apply_plan_cannot_be_combined_with_plan(cli, saved):
    repo, _, path = saved()
    result = cli(repo.root, "setup", "--apply-plan", str(path), "--plan")
    assert result.code == 2
    assert "--apply-plan" in result.err
    assert repo.calls("uv") == []


def test_apply_plan_cannot_be_combined_with_select(cli, saved):
    repo, _, path = saved()
    result = cli(repo.root, "setup", "--apply-plan", str(path), "--select", "mypy", "--yes")
    assert result.code == 2
    assert "--apply-plan" in result.err
    assert repo.calls("uv") == []


def test_format_is_only_accepted_with_plan(cli, repo):
    result = cli(repo.root, "setup", "--format", "json")
    assert result.code == 2
    assert "--format" in result.err
