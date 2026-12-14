from __future__ import annotations

import stat
import sys
import textwrap
from pathlib import Path

import pytest


class Repo:
    """A throwaway repository with fake tools in .venv/bin, so tests never depend on real tools."""

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / ".venv" / "bin").mkdir(parents=True)

    def write(self, rel: str, content: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip("\n"), encoding="utf-8")
        return path

    def tool(self, name: str, stdout: str = "", stderr: str = "", exit_code: int = 0) -> None:
        """Create a fake executable that prints canned output and exits with a fixed code."""
        script = self.root / ".venv" / "bin" / name
        script.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            f"sys.stdout.write({stdout!r})\n"
            f"sys.stderr.write({stderr!r})\n"
            f"sys.exit({exit_code})\n",
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repo:
    # Keep real tools on the machine out of the way: only .venv/bin is searched.
    monkeypatch.setenv("PATH", "/nonexistent")
    r = Repo(tmp_path)
    r.write(
        "pyproject.toml",
        """
        [build-system]
        requires = ["hatchling"]
        build-backend = "hatchling.build"

        [project]
        name = "demo"
        version = "1.0.0"
        description = "Demo"
        readme = "README.md"
        license = "MIT"
        dependencies = ["requests>=2"]

        [dependency-groups]
        dev = ["ruff", "pytest"]
        """,
    )
    r.write("src/demo/__init__.py", "VALUE = 1\n")
    r.write("tests/test_demo.py", "def test_ok():\n    assert True\n")
    r.write("CHANGELOG.md", "# Changelog\n")
    return r
