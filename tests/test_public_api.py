import json
import sys
from pathlib import Path

import pytest

from pyrepnix import api
from pyrepnix.cli import main


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "sample"\nversion = "1.0.0"\n[tool.pyrepnix.categories]\nlint = "required"\n',
        encoding="utf-8",
    )
    (tmp_path / "sample.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def test_cli_parity(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for function, arguments in [
        (api.audit, ["audit"]),
        (api.plan, ["check", "--plan"]),
    ]:
        result = function(project)
        assert main([*arguments, "-C", str(project), "--format", "json"]) == result.exit_code
        assert json.loads(capsys.readouterr().out) == result.to_dict()
        assert json.loads(json.dumps(result.report)) == result.report


def test_check_redaction_and_default_no_writes(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXAMPLE_API_TOKEN", "very-sensitive-token")
    (project / "pyproject.toml").write_text(
        '[project]\nname = "sample"\nversion = "1.0.0"\n'
        '[[tool.pyrepnix.custom-checks]]\nid = "sample-check"\ncategory = "lint"\n'
        f'command = [{json.dumps(sys.executable)}, "-c", "print(\'very-sensitive-token\'); raise SystemExit(1)"]\n',
        encoding="utf-8",
    )
    result = api.check(project, category="lint")
    assert result.exit_code == result.report["summary"]["exitCode"]
    assert "very-sensitive-token" not in json.dumps(result.report)
    assert set(path.name for path in project.iterdir()) == {"pyproject.toml", "sample.py"}


def test_api_errors(project: Path) -> None:
    with pytest.raises(api.APIError, match="not a directory") as missing:
        api.audit(project / "missing")
    assert missing.value.exit_code == 2
    with pytest.raises(api.APIError, match="Unknown category"):
        api.plan(project, category="unknown")
    with pytest.raises(api.APIError, match="not installed"):
        api.audit(project, plugins=("missing-entry-point",))
    (project / "pyproject.toml").write_text("[tool.\n", encoding="utf-8")
    with pytest.raises(api.APIError):
        api.check(project)


def test_plugins_are_not_discovered_by_default(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        pytest.fail("unexpected plugin discovery")

    monkeypatch.setattr("pyrepnix.plugins.metadata.entry_points", fail)
    api.audit(project)
    api.plan(project)
    api.check(project, category="lint")


@pytest.mark.parametrize(
    "metadata",
    [
        'project = "bad"',
        'tool = "bad"',
        '[tool]\npoetry = "bad"',
        '[project]\ndependencies = "bad"',
        "[project]\noptional-dependencies = []",
        "[project.optional-dependencies]\ntest = [false]",
        "dependency-groups = []",
        '[tool.poetry.group]\ndev = "bad"',
        "[tool.uv]\ndev-dependencies = [1]",
        '[tool.pdm]\ndev-dependencies = "bad"',
    ],
)
def test_invalid_metadata(project: Path, metadata: str, capsys: pytest.CaptureFixture[str]) -> None:
    (project / "pyproject.toml").write_text(metadata, encoding="utf-8")
    for function in (api.audit, api.plan, api.check):
        with pytest.raises(api.APIError, match="invalid metadata"):
            function(project)
    assert main(["check", "-C", str(project)]) == 2
    assert "invalid metadata" in capsys.readouterr().err
    main(["audit", "-C", str(project), "--format", "json"])
    assert "invalid metadata" in capsys.readouterr().out


def test_empty_base_uses_working_tree(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def changes(root: Path, base: str | None, timeout: float) -> list[str]:
        assert root == project.resolve()
        assert base is None
        return []

    monkeypatch.setattr(api, "changed_files", changes)
    assert api.plan(project, base="") == api.plan(project, changed=True)
    result = api.check(project, base="")
    assert result.report["inputs"].get("base") is None
