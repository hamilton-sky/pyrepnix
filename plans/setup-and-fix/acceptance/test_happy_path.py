"""Happy path of the setup-and-fix spec."""

from __future__ import annotations

from setup_fix_support import parse_plan


# 1. `pyrepnix setup --plan` -> audit runs, baseline recommendations are turned into packages and sections ->
#    the plan is printed, nothing changes.
# 2. `pyrepnix setup` on a terminal -> plan printed, `Apply this plan? [y/N]` -> `y` -> sections appended,
#    `uv add --dev ...` runs -> `Done.` exit 0.
# 3. `pyrepnix setup --plan` again -> `Nothing left to add.`
def test_setup_happy_path_on_a_terminal(cli, repo):
    repo.tool("uv", installs=True)
    before = repo.snapshot()
    preview = cli(repo.root, "setup", "--plan")
    assert preview.code == 0, preview.text
    assert "uv add --dev" in preview.out
    assert repo.snapshot() == before

    applied = cli(repo.root, "setup", terminal="y")
    assert applied.code == 0, applied.text
    assert "Apply this plan? [y/N]" in applied.text
    assert "Done." in applied.out
    (call,) = repo.calls("uv")
    assert call["argv"][:2] == ["add", "--dev"]

    again = cli(repo.root, "setup", "--plan")
    assert again.code == 0, again.text
    assert "Nothing left to add." in again.out
    assert parse_plan(cli(repo.root, "setup", "--plan", "--format", "json"))["nothingToAdd"] is True


# 4. `pyrepnix fix` -> `ruff check --fix .`, `ruff format .` run -> check report for lint and format -> exit 0.
def test_fix_happy_path(cli, make_repo):
    repo = make_repo("uv", extra='\n[dependency-groups]\ndev = ["ruff"]\n\n[tool.ruff.format]\n')
    repo.tool("ruff", default=(0, "[]", "", 0))
    result = cli(repo.root, "fix")
    assert result.code == 0, result.text
    assert [c["argv"] for c in repo.calls("ruff") if "--fix" in c["argv"] or c["argv"][:2] == ["format", "."]] == [
        ["check", "--fix", "."],
        ["format", "."],
    ]
