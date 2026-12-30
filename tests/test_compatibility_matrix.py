from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compatibility.py"
spec = importlib.util.spec_from_file_location("compatibility_matrix", SCRIPT)
assert spec is not None and spec.loader is not None
compatibility = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = compatibility
spec.loader.exec_module(compatibility)


def test_default_and_selected_projects():
    projects = compatibility.load_projects()
    assert len(projects) == 60
    assert compatibility.select_projects(projects, []) == projects
    assert {project.manager for project in projects} >= {"pip", "uv", "poetry", "hatch"}
    assert (
        compatibility.select_projects(projects, ["django/django", "fastapi/fastapi", "django/django"]) == projects[:2]
    )
    with pytest.raises(ValueError, match="Unknown compatibility project"):
        compatibility.select_projects(projects, ["invalid/project"])


@pytest.mark.parametrize(
    "overrides",
    [
        {"repository": "../project"},
        {"revision": "main"},
        {"scopes": 0},
        {"scopes": True},
        {"manager": ""},
        {"requiredActive": []},
        {"requiredActive": ["pytest", "pytest"]},
    ],
)
def test_manifest_rejects_invalid_entries(tmp_path, overrides):
    row = {
        "repository": "owner/project",
        "revision": "a" * 40,
        "manager": "pip",
        "scopes": 1,
        "requiredActive": ["pytest"],
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps([{**row, **overrides}]), encoding="utf-8")
    with pytest.raises(ValueError):
        compatibility.load_projects(path)


def test_manifest_rejects_duplicate_repositories(tmp_path):
    row = {
        "repository": "owner/project",
        "revision": "a" * 40,
        "manager": "pip",
        "scopes": 1,
        "requiredActive": ["pytest"],
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps([row, {**row, "repository": "Owner/Project"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        compatibility.load_projects(path)


def test_verification_reports_all_failures(tmp_path, monkeypatch, capsys):
    projects = compatibility.load_projects()[:3]

    def verify_project(_base, project):
        if project == projects[1]:
            return f"Passed {project.repository}"
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(compatibility, "verify_project", verify_project)
    with pytest.raises(RuntimeError, match="2 of 3 compatibility projects failed"):
        compatibility.verify(tmp_path, projects)
    output = capsys.readouterr()
    assert f"Passed {projects[1].repository}" in output.out
    for project in (projects[0], projects[2]):
        assert f"Failed {project.repository}: simulated failure" in output.err
