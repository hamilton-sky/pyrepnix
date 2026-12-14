"""Story 2: Apply a setup plan."""

from __future__ import annotations

import pytest
from setup_fix_support import BASELINE_PACKAGES, parse_plan

MARKER = "# Added by pyrepnix setup"

ALL_PRESENT = """
[dependency-groups]
dev = ["mypy", "ruff", "pytest", "pip-audit"]

[tool.mypy]
strict = true

[tool.ruff.format]
quote-style = "double"
"""


def plan_json(cli, repo, *extra):
    return parse_plan(cli(repo.root, "setup", "--plan", "--format", "json", *extra))


# - [ ] On a terminal, `pyrepnix setup` prints the plan and asks `Apply this plan? [y/N]`; `y` or `yes` (any case)
#   applies it, ...
@pytest.mark.parametrize("answer", ["y", "yes", "Y", "YES", "Yes"])
def test_answering_yes_on_a_terminal_applies_the_plan(cli, repo, answer):
    repo.tool("uv", installs=True)
    result = cli(repo.root, "setup", terminal=answer)
    assert result.code == 0, result.text
    assert "Apply this plan? [y/N]" in result.text
    assert "[tool.mypy]" in result.out
    assert MARKER in repo.read("pyproject.toml").decode()
    assert len(repo.calls("uv")) == 1


# - [ ] ... anything else (including end of input) changes nothing and exits 1.
@pytest.mark.parametrize("answer", ["n", "N", "", "no", "maybe", "yep", None])
def test_any_other_answer_changes_nothing_and_exits_1(cli, repo, answer):
    repo.tool("uv", installs=True)
    before = repo.snapshot()
    result = cli(repo.root, "setup", terminal=answer)
    assert result.code == 1, result.text
    assert "Apply this plan? [y/N]" in result.text
    assert repo.snapshot() == before
    assert repo.calls() == []


# - [ ] When standard input is not a terminal, `pyrepnix setup` without `--yes` changes nothing, says to pass
#   `--yes`, and exits 2.
def test_without_a_terminal_and_without_yes_nothing_changes_and_it_says_to_pass_yes(cli, repo):
    repo.tool("uv", installs=True)
    before = repo.snapshot()
    result = cli(repo.root, "setup")
    assert result.code == 2
    assert "--yes" in result.text
    assert repo.snapshot() == before
    assert repo.calls() == []


# - [ ] With `--yes` it applies without asking.
def test_yes_applies_without_asking(cli, repo):
    repo.tool("uv", installs=True)
    result = cli(repo.root, "setup", "--yes", no_prompt=True)
    assert result.code == 0, result.text
    assert "Apply this plan? [y/N]" not in result.text
    assert MARKER in repo.read("pyproject.toml").decode()


# - [ ] Applying appends the planned sections to the end of `pyproject.toml` under a `# Added by pyrepnix setup`
#   comment; every byte that was in the file before stays, in place, as the start of the new file.
def test_applying_appends_sections_under_the_comment_and_keeps_every_old_byte(cli, repo):
    repo.tool("uv", installs=True)
    old = repo.read("pyproject.toml")
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 0, result.text
    new = repo.read("pyproject.toml")
    assert new.startswith(old)
    appended = new[len(old) :].decode()
    assert MARKER in appended
    assert appended.index(MARKER) < appended.index("[tool.mypy]")
    assert "[tool.mypy]" in appended
    assert "[tool.ruff.format]" in appended


# - [ ] An existing `[tool.X]` section is never rewritten or duplicated.
def test_an_existing_section_is_never_rewritten_or_duplicated(cli, make_repo):
    repo = make_repo("uv", extra='\n[tool.mypy]\nstrict = true\nfiles = ["src"]\n')
    repo.tool("uv", installs=True)
    old = repo.read("pyproject.toml")
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 0, result.text
    new = repo.read("pyproject.toml")
    assert new.startswith(old)
    assert new.decode().count("[tool.mypy]") == 1
    assert new.decode().count("[tool.ruff.format]") == 1


# - [ ] After appending, it runs the install command (the argv from the plan, with its first word resolved in the
#   project's virtual environment first, then PATH; ...) and exits 0 when it succeeds.
def test_the_install_command_runs_after_the_append_with_the_planned_arguments(cli, repo):
    repo.tool("uv", installs=True)
    packages = plan_json(cli, repo)["install"]["argv"][3:]
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 0, result.text
    (call,) = repo.calls("uv")
    assert call["argv"] == ["add", "--dev", *packages]
    assert set(packages) == BASELINE_PACKAGES
    assert MARKER in call["pyproject"]


def test_the_installer_is_found_on_path_when_the_virtual_environment_has_none(cli, repo, tmp_path, monkeypatch):
    bin_dir = tmp_path / "on-path"
    repo.tool("uv", directory=bin_dir, installs=True)
    monkeypatch.setenv("PATH", str(bin_dir))
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 0, result.text
    assert len(repo.calls("uv")) == 1


def test_the_installer_in_the_virtual_environment_wins_over_path(cli, repo, tmp_path, monkeypatch):
    bin_dir = tmp_path / "on-path"
    other_log = tmp_path / "other"
    repo.tool("uv", installs=True)
    (other_log).mkdir()
    monkeypatch.setenv("PATH", str(bin_dir))
    shadow = repo.tool("uv", directory=bin_dir, default=(7, "", "wrong uv", 0))
    assert shadow.is_file()
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 0, result.text
    assert len(repo.calls("uv")) == 1


# - [ ] A failing install exits 2 and shows its output.
def test_a_failing_install_exits_2_shows_its_output_and_keeps_the_appended_sections(cli, repo):
    repo.tool("uv", default=(3, "resolver said no\n", "network is down\n", 0))
    old = repo.read("pyproject.toml")
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 2
    assert "resolver said no" in result.text
    assert "network is down" in result.text
    new = repo.read("pyproject.toml")
    assert new.startswith(old)
    assert MARKER in new.decode()


# - [ ] A plan with conflicts, an installer that cannot be found, or an append that would not parse as TOML or would
#   change an existing value is refused with exit 2 before any file is written.
def test_a_plan_with_conflicts_is_refused_before_any_file_is_written(cli, make_repo):
    repo = make_repo("uv", extra='\n[dependency-groups]\ndev = ["ruff"]\n\n[tool.ruff.format]\n')
    repo.tool("uv", installs=True)
    plan = plan_json(cli, repo, "--select", "black")
    assert any(set(c["providers"]) == {"black", "ruff-format"} for c in plan["conflicts"])
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--yes", "--select", "black")
    assert result.code == 2
    assert "black" in result.err
    assert repo.snapshot() == before
    assert repo.calls() == []


def test_an_installer_that_cannot_be_found_is_refused_before_any_file_is_written(cli, repo):
    assert plan_json(cli, repo)["install"]["argv"][0] == "uv"
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 2
    assert "uv" in result.err
    assert repo.snapshot() == before


def test_an_append_that_would_not_parse_is_refused_before_any_file_is_written(cli, make_repo):
    repo = make_repo("uv", extra="\n[tool]\nruff = { line-length = 100 }\n")
    repo.tool("uv", installs=True)
    plan = plan_json(cli, repo, "--select", "ruff-format")
    assert any("ruff-format" in c["providers"] for c in plan["conflicts"])
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--yes", "--select", "ruff-format")
    assert result.code == 2
    assert "ruff" in result.err
    assert repo.snapshot() == before
    assert repo.calls() == []


# - [ ] A plan with nothing to add prints `Nothing left to add.` and exits 0 without prompting.
def test_a_plan_with_nothing_to_add_exits_0_without_prompting_on_a_terminal(cli, make_repo):
    repo = make_repo("uv", extra=ALL_PRESENT)
    before = repo.snapshot()
    result = cli(repo.root, "setup", no_prompt=True)
    assert result.code == 0, result.text
    assert "Nothing left to add." in result.out
    assert repo.snapshot() == before


def test_a_plan_with_nothing_to_add_exits_0_without_yes_off_a_terminal(cli, make_repo):
    repo = make_repo("uv", extra=ALL_PRESENT)
    result = cli(repo.root, "setup")
    assert result.code == 0, result.text
    assert "Nothing left to add." in result.out


# - [ ] Round trip: on a uv fixture repo whose fake `uv` creates the installed tools' executables in `.venv/bin`,
#   `setup --plan --format json` lists packages and sections, `setup --yes` exits 0, and a second
#   `setup --plan --format json` reports `"nothingToAdd": true`.
def test_round_trip(cli, repo):
    repo.tool("uv", installs=True)
    first = plan_json(cli, repo)
    assert set(first["packages"]) == BASELINE_PACKAGES
    assert {s["table"] for s in first["sections"]} == {"tool.mypy", "tool.ruff.format"}
    assert first["nothingToAdd"] is False
    applied = cli(repo.root, "setup", "--yes")
    assert applied.code == 0, applied.text
    for package in BASELINE_PACKAGES:
        assert (repo.root / ".venv" / "bin" / package).is_file()
    second = plan_json(cli, repo)
    assert second["nothingToAdd"] is True
    assert second["packages"] == []
    assert second["sections"] == []
