"""Shared helpers for the setup-and-fix acceptance tests: throwaway repositories with fake tools, a CLI runner."""

from __future__ import annotations

import hashlib
import json
import stat
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

BASE_PYPROJECT = """
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "demo"
version = "1.0.0"
description = "Demo"
readme = "README.md"
license = "MIT"
dependencies = []
"""

MARKER_FILES = {
    "uv": ("uv.lock", "version = 1\n"),
    "poetry": ("poetry.lock", "# poetry lock\n"),
    "pdm": ("pdm.lock", "# pdm lock\n"),
    "pipenv": ("Pipfile", "[packages]\n"),
    "hatch": ("hatch.toml", "# hatch\n"),
}

BASELINE_PROVIDERS = {"mypy", "ruff", "ruff-format", "pytest", "pip-audit"}
BASELINE_PACKAGES = {"mypy", "ruff", "pytest", "pip-audit"}

FAKE_TOOL = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
cwd = os.getcwd()
pyproject = None
if os.path.exists("pyproject.toml"):
    with open("pyproject.toml", encoding="utf-8") as handle:
        pyproject = handle.read()
with open({log!r}, "a", encoding="utf-8") as handle:
    handle.write(json.dumps({{"tool": {name!r}, "argv": args, "pyproject": pyproject}}) + "\\n")
code, out, err, pause = {default!r}
for prefix, rule_code, rule_out, rule_err, rule_pause in {rules!r}:
    if args[: len(prefix)] == prefix:
        code, out, err, pause = rule_code, rule_out, rule_err, rule_pause
        break
if pause:
    time.sleep(pause)
if {installs!r} and args[:1] == ["add"]:
    bin_dir = os.path.join(cwd, ".venv", "bin")
    os.makedirs(bin_dir, exist_ok=True)
    for arg in args[1:]:
        if arg.startswith("-"):
            continue
        path = os.path.join(bin_dir, arg)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!" + {python!r} + "\\nimport sys\\nsys.exit(0)\\n")
        os.chmod(path, 0o755)
sys.stdout.write(out)
sys.stderr.write(err)
sys.exit(code)
"""


class Repo:
    """A throwaway repository. Fake tools live in .venv/bin (or any directory) and log every call outside it."""

    def __init__(self, root: Path, logs: Path) -> None:
        self.root = root
        self.log = logs / "calls.jsonl"
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.log.touch()

    def write(self, rel: str, content: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip("\n"), encoding="utf-8")
        return path

    def read(self, rel: str) -> bytes:
        return (self.root / rel).read_bytes()

    def sha256(self, rel: str) -> str:
        return hashlib.sha256(self.read(rel)).hexdigest()

    def snapshot(self) -> dict[str, bytes]:
        """Every file of the repository (the virtual environment included) by relative path."""
        return {
            p.relative_to(self.root).as_posix(): p.read_bytes() for p in sorted(self.root.rglob("*")) if p.is_file()
        }

    def tool(
        self,
        name: str,
        *,
        directory: Path | None = None,
        default: tuple[int, str, str, float] = (0, "", "", 0),
        rules: list[tuple[list[str], int, str, str, float]] | None = None,
        installs: bool = False,
        interpreter: str | None = None,
    ) -> Path:
        """Create a fake executable. `rules` map an argument prefix to (exit code, stdout, stderr, seconds to sleep)."""
        target = directory if directory is not None else self.root / ".venv" / "bin"
        target.mkdir(parents=True, exist_ok=True)
        script = target / name
        script.write_text(
            FAKE_TOOL.format(
                python=interpreter or sys.executable,
                log=str(self.log),
                name=name,
                default=default,
                rules=rules or [],
                installs=installs,
            ),
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        return script

    def calls(self, tool: str | None = None) -> list[dict[str, Any]]:
        entries = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [e for e in entries if tool is None or e["tool"] == tool]


@dataclass
class Result:
    code: int
    out: str
    err: str

    @property
    def text(self) -> str:
        return self.out + self.err


class FakeTerminal:
    """A standard input that is a terminal and answers with one line (None means end of input)."""

    def __init__(self, answer: str | None) -> None:
        self.answer = answer

    def isatty(self) -> bool:
        return True

    def readline(self, *_: object) -> str:
        if self.answer is None:
            return ""
        answer, self.answer = self.answer, None
        return answer + "\n"

    def read(self, *_: object) -> str:
        return self.readline()

    def __iter__(self) -> FakeTerminal:
        return self

    def __next__(self) -> str:
        line = self.readline()
        if not line:
            raise StopIteration
        return line


class ExplodingTerminal(FakeTerminal):
    """A terminal that must never be read from."""

    def __init__(self) -> None:
        super().__init__(None)

    def readline(self, *_: object) -> str:
        pytest.fail("the command prompted although there was nothing to ask")


class NotATerminal:
    def isatty(self) -> bool:
        return False

    def readline(self, *_: object) -> str:
        return ""

    def read(self, *_: object) -> str:
        return ""

    def __iter__(self) -> NotATerminal:
        return self

    def __next__(self) -> str:
        raise StopIteration


def write_pyproject(repo: Repo, extra: str = "", base: str = BASE_PYPROJECT) -> None:
    repo.write("pyproject.toml", textwrap.dedent(base).lstrip("\n") + textwrap.dedent(extra))


def parse_plan(result: Result) -> dict[str, Any]:
    assert result.code == 0, result.text
    plan = json.loads(result.out)
    assert isinstance(plan, dict)
    return plan


def fixer_calls(repo: Repo) -> list[tuple[str, list[str]]]:
    """The calls that are fix commands (not the read-only check commands that the re-check runs)."""
    fixers = [
        ("ruff", ["check", "--fix", "."]),
        ("isort", ["."]),
        ("ruff", ["format", "."]),
        ("black", ["."]),
        ("codespell", ["-w"]),
    ]
    return [(c["tool"], c["argv"]) for c in repo.calls() if (c["tool"], c["argv"]) in fixers]
