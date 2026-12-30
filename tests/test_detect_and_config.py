from __future__ import annotations

from pathlib import Path

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, load_config, parse_config
from pyrepnix.repository.detect import detect_repository


def test_detects_dependencies_roles_and_manager(repo) -> None:
    repo.write("uv.lock", "")
    repo.write("requirements-dev.txt", "Pytest_Cov==5.0  # coverage\n-e .\n")
    ctx = detect_repository(repo.root)
    assert ctx.env_manager == "uv"
    assert ctx.declares("ruff") and ctx.declares("pytest-cov") and ctx.declares("requests")
    assert "library" in ctx.roles
    assert ctx.test_files == ["tests/test_demo.py"]
    assert "src/demo/__init__.py" in ctx.source_files
    assert ".venv" not in {f.split("/")[0] for f in ctx.files}


def test_poetry_dependencies(repo) -> None:
    repo.write(
        "pyproject.toml",
        """
        [tool.poetry]
        name = "x"
        [tool.poetry.dependencies]
        python = "^3.11"
        fastapi = "*"
        [tool.poetry.group.dev.dependencies]
        mypy = "*"
        """,
    )
    ctx = detect_repository(repo.root)
    assert ctx.env_manager == "poetry"
    assert ctx.declares("mypy") and not ctx.declares("python")
    assert ctx.frameworks == ["fastapi"] and "web-app" in ctx.roles


def test_config_is_strict_with_suggestions() -> None:
    with pytest.raises(ConfigError, match="Did you mean 'dead-code'"):
        parse_config({"categories": {"deadcode": {"mode": "required"}}})
    with pytest.raises(ConfigError, match="Did you mean 'severity-threshold'"):
        parse_config({"severity-treshold": "error"})


def test_config_values() -> None:
    config = parse_config(
        {
            "categories": {"tests": {"mode": "required"}, "lint": "off"},
            "severity-threshold": "error",
            "execution": {"jobs": 4, "timeout-seconds": 60},
            "policies": {"licenses": {"deny": ["GPL-3.0"]}, "coverage": {"lines": 85}},
            "custom-checks": [{"id": "x", "category": "tests", "command": "python -c 'pass'"}],
        }
    )
    assert config.mode("tests") == "required" and config.mode("lint") == "off" and config.mode("types") == "optional"
    assert config.jobs == 4 and config.coverage_min == 85
    assert config.custom_checks[0].command == ["python", "-c", "pass"]


def test_scope_modes_parse_and_resolve() -> None:
    config = parse_config(
        {
            "categories": {"tests": "required"},
            "scopes": {
                "packages/a": {"categories": {"tests": "off", "lint": {"mode": "required"}}},
            },
        }
    )
    assert config.mode("tests", "packages/a") == "off"
    assert config.mode("lint", "packages/a") == "required"
    assert config.mode("tests") == "required"
    assert config.mode("tests", "packages/b") == "required"
    assert config.mode("types", "packages/a") == "optional"


def test_scope_config_is_strict() -> None:
    with pytest.raises(ConfigError, match="Did you mean 'tests'"):
        parse_config({"scopes": {"a": {"categories": {"test": "off"}}}})
    with pytest.raises(ConfigError, match="Did you mean 'categories'"):
        parse_config({"scopes": {"a": {"categorys": {}}}})
    with pytest.raises(ConfigError, match="mode must be one of"):
        parse_config({"scopes": {"a": {"categories": {"tests": "sometimes"}}}})


def test_load_config_rejects_unknown_scope() -> None:
    pyproject = {"tool": {"pyrepnix": {"scopes": {"packages/c": {"categories": {"tests": "off"}}}}}}
    with pytest.raises(ConfigError, match=r"Unknown scope 'packages/c'\."):
        load_config(Path("/nonexistent"), pyproject, scopes=[".", "packages/a"])
    assert load_config(Path("/nonexistent"), pyproject).scope_modes == {"packages/c": {"tests": "off"}}


def test_cli_rejects_unknown_scope(repo, capsys) -> None:
    repo.write(
        "pyproject.toml",
        """
        [project]
        name = "demo"
        version = "1"
        [tool.uv.workspace]
        members = ["packages/*"]
        [tool.pyrepnix.scopes."packages/x"]
        categories = { tests = "off" }
        """,
    )
    repo.write("packages/a/pyproject.toml", '[project]\nname = "a"\nversion = "1"\n')
    code = main(["--no-color", "-C", str(repo.root), "check"])
    err = capsys.readouterr().err
    assert code == 2
    assert "invalid configuration" in err
    assert "Did you mean 'packages/a'?" in err


def test_tests_alone_are_a_python_project(tmp_path) -> None:
    (tmp_path / "test_example.py").write_text("def test_ok(): pass\n")
    ctx = detect_repository(tmp_path)
    assert ctx.is_python and not ctx.source_files and ctx.test_files == ["test_example.py"]


@pytest.mark.parametrize(
    ("text", "field"),
    [
        ('[tests]\ncommand = "pytest \'bad"', "tests.command"),
        ('[[custom-checks]]\nid = "x"\ncategory = "lint"\ncommand = []', "custom-checks[0].command"),
        ("[policies.coverage]\nlines = true", "policies.coverage.lines"),
        ("[policies.coverage]\nlines = 101", "policies.coverage.lines"),
        ('[policies.licenses]\nallow = ["MIT", 123]', "policies.licenses.allow"),
        ('[policies.licenses]\ndeny = ["GPL-3.0", true]', "policies.licenses.deny"),
        ('[providers]\ndisable = ["ruff", 123]', "providers.disable"),
        ("severity-threshold = []", "severity-threshold"),
    ],
)
def test_invalid_input_identifies_the_setting(repo, capsys, text, field) -> None:
    repo.write("pyrepnix.toml", text)
    assert main(["check", "-C", str(repo.root)]) == 2
    assert field in capsys.readouterr().err


@pytest.mark.parametrize("command", ["check", "fix"])
def test_broken_project_configuration_stops_before_running_tools(repo, capsys, command) -> None:
    repo.write("pyproject.toml", "[tool.pyrepnix\n")
    assert main([command, "-C", str(repo.root)]) == 2
    assert "pyproject.toml could not be parsed" in capsys.readouterr().err
