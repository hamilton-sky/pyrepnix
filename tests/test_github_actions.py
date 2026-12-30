from __future__ import annotations

import json
from pathlib import Path

from pyrepnix import __version__
from pyrepnix.cli import main
from pyrepnix.github_actions import WORKFLOW_PATH, append_step_summary


def setup(repo, *args: str) -> int:
    return main(["-C", str(repo.root), "--no-color", "setup", *args])


def test_workflow_preview_saved_apply_idempotency(repo, capsys, tmp_path: Path):
    repo.tool("ruff")
    assert setup(repo, "--select", "ruff", "--ci", "github", "--plan", "--format", "json") == 0
    data = json.loads(capsys.readouterr().out)
    target = repo.root / WORKFLOW_PATH
    assert data["ci"] == "github"
    assert data["files"][WORKFLOW_PATH] is None
    assert f"pyrepnix=={__version__}" in data["workflow"]
    assert "contents: read" in data["workflow"]
    assert "pull_request_target" not in data["workflow"]
    assert not target.exists()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(data), encoding="utf-8")
    assert setup(repo, "--apply-plan", str(plan), "--yes") == 0
    assert target.read_text() == data["workflow"]
    assert setup(repo, "--select", "ruff", "--ci", "github", "--yes") == 0
    assert target.read_text() == data["workflow"]


def test_workflow_conflict_preserves_existing(repo):
    target = repo.write(WORKFLOW_PATH, "existing workflow\n")
    assert setup(repo, "--select", "ruff", "--ci", "github", "--yes") == 2
    assert target.read_text() == "existing workflow\n"


def test_step_summary_appends_sanitized_content(tmp_path, monkeypatch):
    target = tmp_path / "summary"
    target.write_text("Prior content\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
    append_step_summary("# check\n<script>alert(1)</script> ![x](https://example.com)")
    result = target.read_text()
    assert result.startswith("Prior content\n# check")
    assert "<script>" not in result
    assert "![x]" not in result
