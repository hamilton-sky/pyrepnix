"""Story 1: Preview a setup plan."""

from __future__ import annotations

import json

import pytest
from setup_fix_support import BASELINE_PACKAGES, BASELINE_PROVIDERS, Repo, parse_plan

PLAN_KEYS = {
    "schemaVersion",
    "kind",
    "root",
    "envManager",
    "select",
    "providers",
    "packages",
    "install",
    "sections",
    "manual",
    "conflicts",
    "files",
    "nothingToAdd",
}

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


# - [ ] `pyrepnix setup --plan` prints, in text, the packages to install, the install command (or the manual
#   step), the `[tool.X]` sections to add, manual steps and conflicts, and exits 0. No file in the repository changes.
def test_plan_text_shows_packages_install_command_and_sections_and_changes_nothing(cli, repo):
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--plan")
    assert result.code == 0, result.text
    for package in BASELINE_PACKAGES:
        assert package in result.out
    assert "uv add --dev" in result.out
    assert "[tool.mypy]" in result.out
    assert "[tool.ruff.format]" in result.out
    assert repo.snapshot() == before


def test_plan_text_shows_conflicts_and_manual_steps(cli, make_repo):
    repo = make_repo("uv", extra='\n[dependency-groups]\ndev = ["ruff"]\n\n[tool.ruff.format]\n')
    result = cli(repo.root, "setup", "--plan", "--select", "black,gitleaks")
    assert result.code == 0, result.text
    assert "black" in result.out
    assert "ruff-format" in result.out
    assert "https://github.com/gitleaks/gitleaks" in result.out


def test_plan_text_for_hatch_shows_the_manual_step_instead_of_a_command(cli, make_repo):
    repo = make_repo("hatch")
    manual = plan_json(cli, repo)["install"]["manual"]
    assert isinstance(manual, str)
    assert manual
    result = cli(repo.root, "setup", "--plan")
    assert result.code == 0, result.text
    assert manual in result.out


# - [ ] `pyrepnix setup --plan --format json` prints one JSON object with `"kind": "pyrepnix-setup-plan"` and
#   `"schemaVersion": 1` and the keys listed under Interfaces.
def test_plan_json_is_one_object_with_kind_schema_version_and_all_keys(cli, repo):
    result = cli(repo.root, "setup", "--plan", "--format", "json")
    assert result.code == 0, result.text
    plan = json.loads(result.out)
    assert isinstance(plan, dict)
    assert plan["kind"] == "pyrepnix-setup-plan"
    assert plan["schemaVersion"] == 1
    assert set(plan) >= PLAN_KEYS
    assert plan["root"] == str(repo.root)
    assert plan["envManager"] == "uv"
    assert plan["select"] is None
    assert plan["nothingToAdd"] is False
    assert plan["conflicts"] == []
    assert plan["files"]["pyproject.toml"] == repo.sha256("pyproject.toml")
    assert plan["files"]["uv.lock"] == repo.sha256("uv.lock")


# - [ ] With no `--select`, the plan covers the audit recommendations whose priority is `baseline` (mypy, ruff,
#   ruff-format, pytest, pip-audit when missing).
def test_default_plan_covers_the_baseline_recommendations(cli, repo):
    plan = plan_json(cli, repo)
    assert set(plan["providers"]) == BASELINE_PROVIDERS
    assert set(plan["packages"]) == BASELINE_PACKAGES
    sections = {(s["provider"], s["table"], s["text"]) for s in plan["sections"]}
    assert sections == {
        ("mypy", "tool.mypy", '[tool.mypy]\nfiles = ["src"]\n'),
        ("ruff-format", "tool.ruff.format", "[tool.ruff.format]\n"),
    }


# - [ ] A provider that is already active contributes nothing.
def test_a_provider_that_is_already_active_contributes_nothing(cli, make_repo):
    repo = make_repo("uv", extra='\n[dependency-groups]\ndev = ["mypy", "pytest"]\n\n[tool.mypy]\nstrict = true\n')
    plan = plan_json(cli, repo)
    assert set(plan["providers"]) == {"ruff", "ruff-format", "pip-audit"}
    assert set(plan["packages"]) == {"ruff", "pip-audit"}
    assert {s["provider"] for s in plan["sections"]} == {"ruff-format"}


# - [ ] `--select black,codespell` plans exactly those provider ids; an unknown id exits 2 and names the valid ids
#   on stderr.
def test_select_plans_exactly_the_named_providers(cli, repo):
    plan = plan_json(cli, repo, "--select", "black,codespell")
    assert plan["select"] == ["black", "codespell"]
    assert set(plan["providers"]) == {"black", "codespell"}
    assert set(plan["packages"]) == {"black", "codespell"}
    assert {(s["provider"], s["table"]) for s in plan["sections"]} == {("black", "tool.black")}


def test_select_with_an_unknown_id_exits_2_and_names_the_valid_ids(cli, repo):
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--plan", "--select", "black,not-a-tool")
    assert result.code == 2
    assert "not-a-tool" in result.err
    for valid in ("mypy", "ruff-format", "codespell", "pip-audit"):
        assert valid in result.err
    assert repo.snapshot() == before


# - [ ] A package shared by two providers (ruff and ruff-format both need `ruff`) appears once.
def test_a_package_shared_by_two_providers_appears_once(cli, repo):
    plan = plan_json(cli, repo, "--select", "ruff,ruff-format")
    assert plan["packages"] == ["ruff"]
    assert plan["install"]["argv"].count("ruff") == 1


# - [ ] The install command matches the environment manager: `uv add --dev …`, `poetry add --group dev …`,
#   `pdm add -dG dev …`, `pipenv install --dev …`, `python -m pip install …` (pip, only when the project has a
#   virtual environment).
@pytest.mark.parametrize(
    ("manager", "prefix"),
    [
        ("uv", ["uv", "add", "--dev"]),
        ("poetry", ["poetry", "add", "--group", "dev"]),
        ("pdm", ["pdm", "add", "-dG", "dev"]),
        ("pipenv", ["pipenv", "install", "--dev"]),
        ("pip", ["python", "-m", "pip", "install"]),
    ],
)
def test_install_command_matches_the_environment_manager(cli, make_repo, manager, prefix):
    repo = make_repo(manager)
    plan = plan_json(cli, repo)
    assert plan["envManager"] == manager
    argv = plan["install"]["argv"]
    assert argv[: len(prefix)] == prefix
    assert sorted(argv[len(prefix) :]) == sorted(BASELINE_PACKAGES)
    assert plan["install"]["manual"] is None


# - [ ] For Hatch, and for pip without a project virtual environment, `install.argv` is null and `install.manual`
#   says what to do.
@pytest.mark.parametrize(("manager", "venv"), [("hatch", True), ("pip", False)])
def test_hatch_and_pip_without_a_venv_have_a_manual_install_step(cli, make_repo, manager, venv):
    repo: Repo = make_repo(manager, venv=venv)
    plan = plan_json(cli, repo)
    assert plan["envManager"] == manager
    assert plan["install"]["argv"] is None
    assert isinstance(plan["install"]["manual"], str)
    assert plan["install"]["manual"].strip()
    assert set(plan["packages"]) == BASELINE_PACKAGES


# - [ ] When nothing is left to add, the text output says `Nothing left to add.` and the JSON has
#   `"nothingToAdd": true`.
def test_nothing_left_to_add_in_text(cli, make_repo):
    repo = make_repo("uv", extra=ALL_PRESENT)
    result = cli(repo.root, "setup", "--plan")
    assert result.code == 0, result.text
    assert "Nothing left to add." in result.out


def test_nothing_left_to_add_in_json(cli, make_repo):
    repo = make_repo("uv", extra=ALL_PRESENT)
    plan = plan_json(cli, repo)
    assert plan["nothingToAdd"] is True
    assert plan["packages"] == []
    assert plan["sections"] == []
    assert plan["install"] == {"argv": None, "manual": None}
