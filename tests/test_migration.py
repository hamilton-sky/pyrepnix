"""Public compatibility checks against real 0.x baseline data."""

import json
import shutil
from pathlib import Path

import pytest

from pyrepnix.cli import main


def test_schema_cli(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["schema"]) == 0
    assert "check" in capsys.readouterr().out.splitlines()
    assert main(["schema", "check"]) == 0
    assert "$schema" in json.loads(capsys.readouterr().out)
    with pytest.raises(SystemExit) as exc:
        main(["schema", "../__init__.py"])
    assert exc.value.code == 2


@pytest.mark.skipif(not shutil.which("ruff"), reason="requires Ruff")
def test_upgrade_from_07_through_010(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # All four releases generated this entry for F401 with this project config.
    baseline = tmp_path / "reviewed.json"
    original = (Path(__file__).parent / "fixtures/migration/reviewed.json").read_bytes()
    baseline.write_bytes(original)
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pyrepnix.baseline]\npath = "reviewed.json"\nfail-on = "new"\n[tool.ruff.lint]\nselect = ["F"]\n',
        encoding="utf-8",
    )
    source = tmp_path / "app.py"
    source.write_text("import sys\n", encoding="utf-8")
    args = ["-C", str(tmp_path), "check", "lint", "--format", "json"]
    assert main(args) == 0
    summary = json.loads(capsys.readouterr().out)["summary"]
    assert (summary["existingFindings"], summary["newFindings"]) == (1, 0)
    source.write_text("import sys\nimport os\n", encoding="utf-8")
    assert main(args) == 1
    summary = json.loads(capsys.readouterr().out)["summary"]
    assert (summary["existingFindings"], summary["newFindings"]) == (1, 1)
    assert baseline.read_bytes() == original


@pytest.mark.parametrize(
    "data",
    [
        {"schemaVersion": 2, "entries": []},
        {"schemaVersion": True, "entries": []},
        {"schemaVersion": 1, "entries": [{"fingerprint": "x", "plugin": "false"}]},
        {"schemaVersion": 1, "entries": [{"fingerprint": "x"}] * 2},
        {"schemaVersion": 1, "entries": [{"fingerprint": "x", "scope": []}]},
    ],
)
def test_unsafe_migration_preserves_baseline(tmp_path: Path, data: dict[str, object]) -> None:
    (tmp_path / "app.py").touch()
    baseline = tmp_path / ".pyrepnix-baseline.json"
    original = json.dumps(data).encode()
    baseline.write_bytes(original)
    for action in ("--write-baseline", "--prune-baseline"):
        assert main(["-C", str(tmp_path), "check", action]) == 2
        assert baseline.read_bytes() == original


def test_future_report_not_used_for_estimates(tmp_path: Path) -> None:
    (tmp_path / "app.py").touch()
    report = tmp_path / "report.json"
    report.write_text('{"schemaVersion":2,"results":[]}', encoding="utf-8")
    assert main(["-C", str(tmp_path), "check", "--plan", "--history", str(report)]) == 2


def test_legacy_check_schema() -> None:
    from jsonschema import Draft202012Validator

    from pyrepnix.schemas import get_schema

    fixture = Path(__file__).parent / "fixtures/migration/check-0.7.json"
    Draft202012Validator(get_schema("check")).validate(json.loads(fixture.read_bytes()))
