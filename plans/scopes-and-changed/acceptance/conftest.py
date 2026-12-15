"""Fixtures for the scopes-and-changed acceptance tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from helpers import GIT, Repo, add_member, install_tools, project_toml


@pytest.fixture
def make_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Factory for an empty repository with fake tools; PATH holds only git."""
    gitbin = tmp_path / "gitbin"
    gitbin.mkdir()
    (gitbin / "git").symlink_to(GIT)
    monkeypatch.setenv("PATH", str(gitbin))
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    for key, value in (
        ("GIT_AUTHOR_NAME", "t"),
        ("GIT_AUTHOR_EMAIL", "t@example.com"),
        ("GIT_COMMITTER_NAME", "t"),
        ("GIT_COMMITTER_EMAIL", "t@example.com"),
    ):
        monkeypatch.setenv(key, value)

    def factory(folder: str = "work") -> Repo:
        logdir = tmp_path / "log"
        logdir.mkdir(exist_ok=True)
        root = tmp_path / folder
        root.mkdir(parents=True, exist_ok=True)
        return Repo(root, logdir)

    return factory


@pytest.fixture
def workspace(make_repo) -> Repo:
    """A uv workspace: root (with tests) and members packages/a and packages/b (each with tests)."""
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("rootproj", "\n[tool.uv.workspace]\nmembers = ['packages/*']\n"))
    repo.write("README.md", "# root\n")
    repo.write("CHANGELOG.md", "# Changelog\n")
    repo.write("src/rootproj/__init__.py", "VALUE = 1\n")
    repo.write("tests/test_root.py", "def test_ok():\n    assert True\n")
    add_member(repo, "packages/a", "pkg-a")
    add_member(repo, "packages/b", "pkg-b")
    repo.write(".gitignore", ".venv/\n__pycache__/\n")
    install_tools(repo)
    return repo


@pytest.fixture
def single(make_repo) -> Repo:
    """A single-package repository."""
    repo = make_repo()
    repo.write("pyproject.toml", project_toml("solo"))
    repo.write("README.md", "# solo\n")
    repo.write("CHANGELOG.md", "# Changelog\n")
    repo.write("src/solo/__init__.py", "VALUE = 1\n")
    repo.write("src/solo/core.py", "def f():\n    return 1\n")
    repo.write("tests/test_solo.py", "def test_ok():\n    assert True\n")
    repo.write(".gitignore", ".venv/\n__pycache__/\n")
    install_tools(repo)
    return repo
