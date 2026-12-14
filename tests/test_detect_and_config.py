from __future__ import annotations

import pytest

from pyrepnix.config.settings import ConfigError, parse_config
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
