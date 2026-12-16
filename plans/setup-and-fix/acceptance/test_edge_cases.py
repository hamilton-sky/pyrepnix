"""Edge cases table of the setup-and-fix spec."""

from __future__ import annotations

import sys

import pytest
from setup_fix_support import parse_plan

from pyrepnix.audit import REASONS

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

MARKER = "# Added by pyrepnix setup"


def plan_json(cli, repo, *extra):
    return parse_plan(cli(repo.root, "setup", "--plan", "--format", "json", *extra))


# | `pyproject.toml` does not parse | plan lists a conflict; apply exits 2 |
def test_a_pyproject_that_does_not_parse_is_a_conflict_in_the_plan_and_blocks_the_apply(cli, repo):
    repo.write("pyproject.toml", '[project\nname = "demo"\n')
    repo.tool("uv", installs=True)
    plan = plan_json(cli, repo)
    assert plan["conflicts"]
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 2
    assert "pyproject.toml" in result.err
    assert repo.snapshot() == before
    assert repo.calls() == []


# | `tool.ruff` defined as an inline table, so appending `[tool.ruff.format]` is invalid TOML | plan lists a
#   conflict for that section; apply exits 2, file untouched |
def test_ruff_as_an_inline_table_is_a_conflict_for_the_format_section(cli, make_repo):
    repo = make_repo("uv", extra="\n[tool]\nruff = { line-length = 100 }\n")
    repo.tool("uv", installs=True)
    plan = plan_json(cli, repo)
    assert any("ruff-format" in c["providers"] for c in plan["conflicts"])
    before = repo.snapshot()
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 2
    assert repo.snapshot() == before
    assert repo.calls() == []


# | No `pyproject.toml` | the sections are written to a new `pyproject.toml` |
def test_without_a_pyproject_the_sections_are_written_to_a_new_one(cli, make_repo):
    repo = make_repo("uv", pyproject=False)
    repo.tool("uv", installs=True)
    plan = plan_json(cli, repo)
    assert plan["files"]["pyproject.toml"] is None
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 0, result.text
    created = repo.read("pyproject.toml").decode()
    assert MARKER in created
    tables = tomllib.loads(created)["tool"]
    assert "mypy" in tables
    assert "format" in tables["ruff"]


# | File does not end with a newline | a newline is added before the appended block; the old bytes stay |
def test_a_file_without_a_final_newline_gets_one_before_the_appended_block(cli, repo):
    old = repo.read("pyproject.toml").rstrip(b"\n")
    (repo.root / "pyproject.toml").write_bytes(old)
    repo.tool("uv", installs=True)
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 0, result.text
    new = repo.read("pyproject.toml")
    assert new.startswith(old)
    assert new[len(old) : len(old) + 1] == b"\n"
    assert MARKER.encode() in new[len(old) :]
    assert tomllib.loads(new.decode())["tool"]["mypy"] == {"files": ["src"]}


# | Black selected while Ruff formatter is active (or mypy with Pyright, Flake8 with Ruff) | conflict naming
#   both providers |
def test_black_with_an_active_ruff_formatter_is_a_conflict_naming_both(cli, make_repo):
    repo = make_repo("uv", extra='\n[dependency-groups]\ndev = ["ruff"]\n\n[tool.ruff.format]\n')
    plan = plan_json(cli, repo, "--select", "black")
    assert [set(c["providers"]) for c in plan["conflicts"]] == [{"black", "ruff-format"}]
    assert plan["conflicts"][0]["reason"]


@pytest.mark.parametrize("pair", [("mypy", "pyright"), ("flake8", "ruff")])
def test_the_other_conflicting_pairs_are_named(cli, repo, pair):
    plan = plan_json(cli, repo, "--select", ",".join(pair))
    assert set(pair) in [set(c["providers"]) for c in plan["conflicts"]]


# | A binary-only provider selected (gitleaks, actionlint) | manual step with its docs link, no package |
@pytest.mark.parametrize(
    ("provider", "docs"),
    [("gitleaks", "https://github.com/gitleaks/gitleaks"), ("actionlint", "https://github.com/rhysd/actionlint")],
)
def test_a_binary_only_provider_is_a_manual_step_with_its_docs_link(cli, repo, provider, docs):
    repo.write(".github/workflows/ci.yml", "name: ci\non: push\njobs: {}\n")
    plan = plan_json(cli, repo, "--select", provider)
    assert plan["packages"] == []
    assert plan["sections"] == []
    assert docs in "\n".join(plan["manual"])
    assert plan["nothingToAdd"] is True


# | A provider that needs project-specific config (coverage minimum, Hypothesis tests, license lists,
#   import-linter contracts) | manual step with the audit's reason; no section |
@pytest.mark.parametrize(
    ("provider", "category"),
    [
        ("coverage", "coverage"),
        ("hypothesis", "property-testing"),
        ("pip-licenses", "licenses"),
        ("import-linter", "architecture"),
    ],
)
def test_a_provider_needing_project_specific_config_is_a_manual_step_with_the_audits_reason(
    cli, repo, provider, category
):
    plan = plan_json(cli, repo, "--select", provider)
    assert [s for s in plan["sections"] if s["provider"] == provider] == []
    assert REASONS[category] in "\n".join(plan["manual"])


# | Hatch, or pip with no project virtual environment | `install.argv` null, `install.manual` set; apply appends
#   sections, prints the manual step, exits 0 |
@pytest.mark.parametrize(("manager", "venv"), [("hatch", True), ("pip", False)])
def test_manual_install_still_appends_the_sections_and_prints_the_step(cli, make_repo, manager, venv):
    repo = make_repo(manager, venv=venv)
    plan = plan_json(cli, repo)
    manual = plan["install"]["manual"]
    assert plan["install"]["argv"] is None
    assert manual
    old = repo.read("pyproject.toml")
    result = cli(repo.root, "setup", "--yes")
    assert result.code == 0, result.text
    new = repo.read("pyproject.toml")
    assert new.startswith(old)
    assert MARKER in new.decode()
    assert manual in result.text
    assert repo.calls() == []


# | Not a Python repository | setup and fix exit 2 like `check` |
def test_setup_in_a_directory_that_is_not_a_python_repository_exits_2(cli, not_a_python_repo):
    for args in (("setup", "--plan"), ("setup", "--plan", "--format", "json"), ("setup", "--yes")):
        result = cli(not_a_python_repo, *args)
        assert result.code == 2
        assert "no Python project" in result.err
    assert [p.name for p in not_a_python_repo.iterdir()] == ["notes.txt"]


# Interfaces: `setup --plan` exits 2 on invalid configuration.
def test_setup_plan_with_an_invalid_configuration_exits_2(cli, make_repo):
    repo = make_repo("uv", extra="\n[tool.pyrepnix]\nnot-a-key = 1\n")
    result = cli(repo.root, "setup", "--plan")
    assert result.code == 2
    assert "invalid configuration" in result.err
