from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from pyrepnix.cli import main
from pyrepnix.repository.toml import TOMLDecodeError, loads_toml

BARE = """
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "demo"
version = "1.0.0"
dependencies = []
"""

MARKERS = {
    "uv": "uv.lock",
    "poetry": "poetry.lock",
    "pdm": "pdm.lock",
    "pipenv": "Pipfile",
    "hatch": "hatch.toml",
}


def plan(repo, capsys, *args: str) -> tuple[int, dict]:
    code = main(["--no-color", "-C", str(repo.root), "setup", "--plan", "--format", "json", *args])
    out = capsys.readouterr().out
    return code, (json.loads(out) if out.strip() else {})


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_default_plan_lists_missing_packages_and_sections(repo, capsys) -> None:
    code, data = plan(repo, capsys)
    assert code == 0
    assert data["kind"] == "pyrepnix-setup-plan"
    assert data["schemaVersion"] == 1
    assert set(data["packages"]) == {"mypy", "pip-audit"}
    assert {s["table"] for s in data["sections"]} == {"tool.mypy", "tool.ruff.format"}
    assert data["nothingToAdd"] is False
    assert data["conflicts"] == []
    assert "pyproject.toml" in data["files"]


def test_default_plan_recommends_pytest_only_without_a_test_runner(repo, capsys) -> None:
    repo.write("pyproject.toml", BARE)
    assert "pytest" in plan(repo, capsys)[1]["packages"]
    repo.write("tests/test_demo.py", "import unittest\n")
    assert "pytest" not in plan(repo, capsys)[1]["packages"]


def test_ruff_appears_once(repo, capsys) -> None:
    repo.write("pyproject.toml", BARE)
    code, data = plan(repo, capsys, "--select", "ruff,ruff-format")
    assert code == 0
    assert data["packages"] == ["ruff"]
    assert data["select"] == ["ruff", "ruff-format"]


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
def test_install_argv_per_manager(repo, capsys, manager, prefix) -> None:
    if manager in MARKERS:
        repo.write(MARKERS[manager], "x\n")
    code, data = plan(repo, capsys)
    assert code == 0
    assert data["envManager"] == manager
    assert data["install"]["argv"] == [*prefix, "mypy", "pip-audit"]
    assert data["install"]["manual"] is None


@pytest.mark.parametrize("manager", ["hatch", "pip"])
def test_manual_install_for_hatch_and_pip_without_venv(repo, capsys, manager) -> None:
    if manager == "hatch":
        repo.write("hatch.toml", "x\n")
    else:
        shutil.rmtree(repo.root / ".venv")
    code, data = plan(repo, capsys)
    assert code == 0
    assert data["install"]["argv"] is None
    assert "mypy" in data["install"]["manual"]


def test_unknown_select_exits_2(repo, capsys) -> None:
    code = main(["-C", str(repo.root), "setup", "--plan", "--select", "mypy,nope"])
    err = capsys.readouterr().err
    assert code == 2
    assert "nope" in err
    assert "mypy" in err


def test_conflict_black_with_active_ruff_format(repo, capsys) -> None:
    repo.write(
        "pyproject.toml",
        BARE + '\n[dependency-groups]\ndev = ["ruff"]\n\n[tool.ruff.format]\nquote-style = "double"\n',
    )
    code, data = plan(repo, capsys, "--select", "black")
    assert code == 0
    assert [c["providers"] for c in data["conflicts"]] == [["black", "ruff-format"]]


def test_conflict_between_two_candidates(repo, capsys) -> None:
    code, data = plan(repo, capsys, "--select", "mypy,pyright")
    assert code == 0
    assert [c["providers"] for c in data["conflicts"]] == [["mypy", "pyright"]]


def test_inline_table_makes_the_append_a_conflict(repo, capsys) -> None:
    repo.write(
        "pyproject.toml",
        BARE + '\n[dependency-groups]\ndev = ["ruff"]\n\n[tool]\nruff = { line-length = 1 }\n',
    )
    code, data = plan(repo, capsys)
    assert code == 0
    assert any(c["providers"] == ["ruff-format"] for c in data["conflicts"])


def test_unparsable_pyproject_is_a_conflict(repo, capsys) -> None:
    repo.write("pyproject.toml", "[project\n")
    code, data = plan(repo, capsys)
    assert code == 0
    assert data["conflicts"]
    assert "could not be parsed" in data["conflicts"][0]["reason"]


def test_binary_only_and_project_specific_providers_become_manual_steps(repo, capsys) -> None:
    code, data = plan(repo, capsys, "--select", "gitleaks,import-linter,coverage")
    assert code == 0
    assert data["sections"] == []
    assert data["packages"] == ["import-linter", "coverage"]
    text = "\n".join(data["manual"])
    assert "https://github.com/gitleaks/gitleaks" in text
    assert "import-linter" in text.lower() or "Import Linter" in text


def test_fully_set_up_repository_has_nothing_to_add(repo, capsys) -> None:
    repo.write(
        "pyproject.toml",
        BARE
        + '\n[dependency-groups]\ndev = ["mypy", "ruff", "pytest", "pip-audit"]\n\n[tool.mypy]\nstrict = true\n'
        + '\n[tool.ruff.format]\nquote-style = "double"\n',
    )
    code, data = plan(repo, capsys)
    assert code == 0
    assert data["nothingToAdd"] is True
    assert data["install"] == {"argv": None, "manual": None}
    code = main(["--no-color", "-C", str(repo.root), "setup", "--plan"])
    assert code == 0
    assert "Nothing left to add." in capsys.readouterr().out


def test_plan_text_and_no_file_changes(repo, capsys) -> None:
    before = snapshot(repo.root)
    code = main(["--no-color", "-C", str(repo.root), "setup", "--plan"])
    out = capsys.readouterr().out
    assert code == 0
    assert "mypy" in out
    assert "[tool.mypy]" in out
    main(["-C", str(repo.root), "setup", "--plan", "--format", "json"])
    assert snapshot(repo.root) == before


def test_setup_without_plan_or_yes_off_a_terminal_asks_for_yes(repo, capsys) -> None:
    repo.tool("python")
    code = main(["-C", str(repo.root), "setup"])
    assert code == 2
    assert "--yes" in capsys.readouterr().err


def test_format_needs_plan(repo, capsys) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["-C", str(repo.root), "setup", "--format", "json"])
    assert stop.value.code == 2


def test_loads_toml() -> None:
    assert loads_toml("[a]\nb = 1\n") == {"a": {"b": 1}}
    with pytest.raises(TOMLDecodeError):
        loads_toml("[a\n")
