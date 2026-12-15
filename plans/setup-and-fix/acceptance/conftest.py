"""Fixtures for the setup-and-fix acceptance tests.

`tests/conftest.py` is not loaded here (this folder is outside `tests/`), so the repository fixtures live here.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from setup_fix_support import (
    BASE_PYPROJECT,
    MARKER_FILES,
    ExplodingTerminal,
    FakeTerminal,
    NotATerminal,
    Repo,
    Result,
    write_pyproject,
)

from pyrepnix.cli import main

MakeRepo = Callable[..., Repo]
Cli = Callable[..., Result]


@pytest.fixture(autouse=True)
def _isolated_path(monkeypatch: pytest.MonkeyPatch) -> None:
    # Keep real tools on the machine out of the way: only a project's .venv/bin (or a test's own directory) is searched.
    monkeypatch.setenv("PATH", "/nonexistent")


@pytest.fixture
def make_repo(tmp_path: Path) -> MakeRepo:
    def make(
        manager: str = "uv",
        *,
        venv: bool = True,
        extra: str = "",
        base: str = BASE_PYPROJECT,
        pyproject: bool = True,
    ) -> Repo:
        root = tmp_path / "repo"
        root.mkdir()
        repo = Repo(root.resolve(), tmp_path / "logs")
        if venv:
            (repo.root / ".venv" / "bin").mkdir(parents=True)
        if pyproject:
            write_pyproject(repo, extra, base)
        if manager in MARKER_FILES:
            name, content = MARKER_FILES[manager]
            repo.write(name, content)
        repo.write("src/demo/__init__.py", "VALUE = 1\n")
        repo.write("tests/test_demo.py", "def test_ok():\n    assert True\n")
        repo.write("CHANGELOG.md", "# Changelog\n")
        return repo

    return make


@pytest.fixture
def repo(make_repo: MakeRepo) -> Repo:
    """A uv repository with a virtual environment and none of the baseline tools."""
    return make_repo("uv")


@pytest.fixture
def cli(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> Cli:
    """Run `pyrepnix -C root ...args` in process. `stdin` is a terminal answering that line, or `False` for none."""

    def run(root: Path, *args: str, terminal: str | bool | None = False, no_prompt: bool = False) -> Result:
        if no_prompt:
            monkeypatch.setattr(sys, "stdin", ExplodingTerminal())
        elif terminal is False:
            monkeypatch.setattr(sys, "stdin", NotATerminal())
        else:
            monkeypatch.setattr(sys, "stdin", FakeTerminal(terminal))
        capsys.readouterr()
        try:
            code = main(["-C", str(root), *args])
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else 1
        captured = capsys.readouterr()
        command = args[0] if args else ""
        if f"invalid choice: '{command}'" in captured.err:
            pytest.fail(f"pyrepnix has no `{command}` command yet: {captured.err.strip().splitlines()[-1]}")
        return Result(code, captured.out, captured.err)

    return run


@pytest.fixture
def not_a_python_repo(tmp_path: Path) -> Path:
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "notes.txt").write_text("nothing here\n", encoding="utf-8")
    return empty
