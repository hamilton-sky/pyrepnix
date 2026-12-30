from __future__ import annotations

import re

import pytest

from pyrepnix.check import HealthRun
from pyrepnix.core.models import Finding, HealthResult
from pyrepnix.reporting.editor import render_editor, vscode_tasks
from pyrepnix.repository.detect import detect_repository


def test_editor_diagnostics(repo):
    result = HealthResult(
        "ruff",
        "Ruff",
        "lint",
        "fail",
        [
            Finding("ruff", "lint", "lint", "warning", "old", file="src/demo.py", line=12, baseline_state="existing"),
            Finding(
                "ruff",
                "lint",
                "lint",
                "error",
                "new\nmessage",
                file=str(repo.root / "src/demo.py"),
                line=5,
                column=4,
                baseline_state="new",
            ),
        ],
    )
    run = HealthRun(detect_repository(repo.root), [result], 1)
    assert render_editor(run).splitlines() == [
        "src/demo.py:5:4: error: new message",
        "src/demo.py:12:1: warning: old",
    ]
    assert render_editor(run, only_new=True) == "src/demo.py:5:4: error: new message"
    result.findings.reverse()
    assert render_editor(run, only_new=True) == "src/demo.py:5:4: error: new message"


@pytest.mark.parametrize("file", [None, "two\nlines.py", "bad\x1b[31m.py", "../outside.py", "/outside.py", "a:1:2.py"])
def test_editor_invalid_locations_and_redaction(repo, monkeypatch, file):
    monkeypatch.setenv("MY_TOKEN", "super-private-value")
    finding = Finding(
        "ruff",
        "lint",
        "lint",
        "error",
        "token=super-private-value\r\nnext\x00line",
        file=file,
        line=-1,
        column=0,
    )
    result = HealthResult("ruff", "Ruff", "lint", "fail", [finding])
    run = HealthRun(detect_repository(repo.root), [result], 1)
    assert render_editor(run) == "pyproject.toml:1:1: error: token=[REDACTED] next line"


def test_editor_reports_missing_checks_and_unlocated_failures(repo):
    run = HealthRun(
        detect_repository(repo.root),
        [
            HealthResult("backend", "Backend", "lint", "error", message="Could not start"),
            HealthResult("tests", "Tests", "tests", "fail", message="No result"),
        ],
        2,
        missing_required=["tests"],
    )
    output = render_editor(run, only_new=True).splitlines()
    assert len(output) == 3
    assert any("Backend: Could not start" in line for line in output)
    assert any("Tests: No result" in line for line in output)
    assert any("has no verified check evidence" in line for line in output)
    assert all(line.startswith("pyproject.toml:1:1: error: ") for line in output)
    assert render_editor(HealthRun(run.ctx, [], 0)) == ""


def test_vscode_task_and_problem_matcher():
    (task,) = vscode_tasks()["tasks"]
    assert task["type"] == "process"
    assert task["command"] == "pyrepnix"
    assert task["args"] == ["check", "--format", "editor"]
    matcher = task["problemMatcher"]
    assert matcher["fileLocation"] == ["relative", "${workspaceFolder}"]
    pattern = matcher["pattern"]
    for severity in ("error", "warning", "info"):
        match = re.fullmatch(pattern["regexp"], f"src/example file.py:1:23: {severity}: detail: hello")
        assert match
        assert match[pattern["file"]] == "src/example file.py"
        assert match[pattern["line"]] == "1"
        assert match[pattern["column"]] == "23"
        assert match[pattern["severity"]] == severity
        assert match[pattern["message"]] == "detail: hello"


def test_editor_redacts_whitespace_bearing_secrets(repo, monkeypatch):
    monkeypatch.setenv("MY_TOKEN", "private  value\nwith spacing")
    finding = Finding("ruff", "lint", "lint", "error", "private  value\nwith spacing")
    run = HealthRun(detect_repository(repo.root), [HealthResult("ruff", "Ruff", "lint", "fail", [finding])], 1)
    assert render_editor(run) == "pyproject.toml:1:1: error: [REDACTED]"


def test_editor_preserves_existing_backslash_in_path(repo):
    import os

    if os.name == "nt":
        pytest.skip("Backslash is a native path separator on Windows")
    repo.write(r"src/literal\name.py", "pass")
    finding = Finding("ruff", "lint", "lint", "error", "problem", file=r"src/literal\name.py")
    run = HealthRun(detect_repository(repo.root), [HealthResult("ruff", "Ruff", "lint", "fail", [finding])], 1)
    assert render_editor(run) == r"src/literal\name.py:1:1: error: problem"


@pytest.mark.parametrize("filename", ["pytest.ini", "tox.ini", "ruff.toml"])
def test_editor_anchors_to_scoped_configuration(repo, filename):
    repo.write(f"member/{filename}", "")
    run = HealthRun(detect_repository(repo.root), [], 2, missing_required=["tests@member"])
    assert render_editor(run).startswith(f"member/{filename}:1:1: error: ")
