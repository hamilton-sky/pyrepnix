"""Use real pytest with each way a project can configure reporting."""

import json
import os
import sys
from pathlib import Path

import pytest

from pyrepnix.cli import main


@pytest.mark.parametrize("options", ["--junitxml=own.xml", "-p no:junitxml", ""])
def test_native_pytest_cannot_prune_after_all_skipped(tmp_path, monkeypatch, capsys, options):
    monkeypatch.setenv("PYTEST_ADDOPTS", options)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="demo"\nversion="1"\ndependencies=["pytest"]\n'
        '[tool.pytest.ini_options]\njunit_family = "xunit2" # junit comment\n'
    )
    case = tmp_path / "test_case.py"
    case.write_text("def test_example(): assert False\n")
    args = ["-C", str(tmp_path), "check"]
    assert main([*args, "--write-baseline"]) == 0
    baseline = tmp_path / ".pyrepnix-baseline.json"
    before = baseline.read_bytes()
    assert json.loads(before)["entries"]
    capsys.readouterr()
    case.write_text("import pytest\n@pytest.mark.skip\ndef test_example(): pass\n")
    assert main([*args, "--format", "json"]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["resolvedFindings"] is None
    assert report["summary"]["testEvidence"] == "incomplete"
    if not options:
        assert report["summary"]["testCounts"]["skipped"] == 1
    if options.startswith("--junitxml"):
        assert 'skipped="1"' in (tmp_path / "own.xml").read_text()
    assert main([*args, "--prune-baseline"]) == 2
    assert baseline.read_bytes() == before
