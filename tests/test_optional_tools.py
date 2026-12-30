import json

import pytest
from test_setup_interactive_sync import _answers

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config


@pytest.mark.parametrize(
    "data",
    [
        {"infrastructure": {"tools": ["unknown"]}},
        {"framework": {"tools": ["django-check", "django-check"]}},
        {"quality": {"max-complexity": False}},
        {"quality": {"min-duplicate-lines": 0}},
    ],
)
def test_reject_invalid_opt_in(data):
    with pytest.raises(ConfigError):
        parse_config(data)


def test_missing_requested_scanner_is_incomplete(repo, capsys):
    repo.write("pyrepnix.toml", '[infrastructure]\ntools = ["trivy"]\n')
    for flags in (["--plan"], []):
        assert main(["-C", str(repo.root), "check", "code-security", *flags, "--format", "json"]) == 2
        report = json.loads(capsys.readouterr().out)
        assert any(
            item["provider"] == "trivy" and not item["available"] for item in report.get("results", report.get("tasks"))
        )


def test_guided_setup_supports_read_only_navigation(repo, capsys, monkeypatch):
    _answers(monkeypatch, "why mypy", "gaps", "preview mypy", "q")
    manifest = repo.root / "pyproject.toml"
    before = manifest.read_bytes()
    assert main(["-C", str(repo.root), "setup", "--interactive"]) == 1
    text = capsys.readouterr().out
    assert "Project inventory" in text and "Annotations" in text and "[tool.mypy]" in text
    assert manifest.read_bytes() == before
