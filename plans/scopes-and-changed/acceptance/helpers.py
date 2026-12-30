"""Helpers for the scopes-and-changed acceptance tests.

Every test drives the CLI (`pyrepnix.cli.main`) on a throwaway repository whose tools are fake
executables in `.venv/bin`. A fake tool records its argv and working directory outside the
repository, so the tests can say what ran, where and on which files.
"""

from __future__ import annotations

import json
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from pyrepnix.cli import main

GIT = shutil.which("git") or "git"

TOOLS = ("ruff", "black", "isort", "bandit", "codespell", "mypy", "pytest")


class Repo:
    def __init__(self, root: Path, logdir: Path) -> None:
        self.root = root
        self.logdir = logdir
        self.log = logdir / "calls.jsonl"
        (root / ".venv" / "bin").mkdir(parents=True)

    def write(self, rel: str, content: str = "") -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip("\n"), encoding="utf-8")
        return path

    def tool(
        self,
        name: str,
        stdout: str = "",
        stderr: str = "",
        exit_code: int = 0,
        by_cwd: dict[str, tuple[str, int]] | None = None,
    ) -> None:
        """A fake executable. `by_cwd` maps a working directory (relative to the root) to (stdout, exit code)."""
        script = self.root / ".venv" / "bin" / name
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            f"root = {str(self.root.resolve())!r}\n"
            "rel = os.path.relpath(os.path.realpath(os.getcwd()), root).replace(os.sep, '/')\n"
            f"with open({str(self.log)!r}, 'a', encoding='utf-8') as fh:\n"
            f"    fh.write(json.dumps({{'tool': {name!r}, 'argv': sys.argv[1:], 'cwd': rel}}) + '\\n')\n"
            f"by_cwd = {by_cwd or {}!r}\n"
            f"out, code = by_cwd.get(rel, ({stdout!r}, {exit_code!r}))\n"
            f"if {name!r} == 'pytest' and code == 0:\n"
            "    from pathlib import Path\n"
            "    if '_pyrepnix_run_evidence' in os.environ.get('PYTEST_PLUGINS', ''):\n"
            "        tests = sorted(Path('tests').glob('test_*.py'))\n"
            "        if tests:\n"
            "            evidence = Path(os.environ['PYTHONPATH'].split(os.pathsep)[0]) / 'calls-1.jsonl'\n"
            "            evidence.write_text(json.dumps([str(tests[0].resolve()), False]) + '\\n')\n"
            "    for arg in sys.argv[1:]:\n"
            "        if arg.startswith('--junitxml='):\n"
            "            with open(arg.split('=', 1)[1], 'w') as report:\n"
            '                report.write(\'<testsuite tests="1"><testcase name="ok"/></testsuite>\')\n'
            "sys.stdout.write(out)\n"
            f"sys.stderr.write({stderr!r})\n"
            "sys.exit(code)\n",
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    def calls(self, tool: str) -> list[dict]:
        if not self.log.exists():
            return []
        rows = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines() if line]
        return [r for r in rows if r["tool"] == tool]

    def git(self, *args: str) -> str:
        done = subprocess.run(  # noqa: S603
            [GIT, "-C", str(self.root), *args], capture_output=True, text=True, check=True
        )
        return done.stdout

    def git_init(self, commit: bool = True, at: Path | None = None) -> None:
        """Initialise git in the repository root, or in `at` (a parent folder) when given."""
        place = str(at or self.root)
        for args in (["init", "-q"], *([["add", "-A"], ["commit", "-q", "-m", "initial"]] if commit else [])):
            subprocess.run([GIT, "-C", place, *args], capture_output=True, text=True, check=True)  # noqa: S603

    def run(self, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
        capsys.readouterr()
        try:
            code = main(["--no-color", "-C", str(self.root), *args])
        except SystemExit as stop:  # argparse usage errors
            code = int(stop.code or 0)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def json(self, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict]:
        code, out, err = self.run(capsys, *args)
        assert out.strip(), f"expected a JSON report on stdout, got nothing (exit {code}, stderr: {err.strip()!r})"
        return code, json.loads(out)


def project_toml(name: str, extra: str = "") -> str:
    return (
        "[build-system]\nrequires = ['hatchling']\nbuild-backend = 'hatchling.build'\n\n"
        f"[project]\nname = '{name}'\nversion = '1.0.0'\ndescription = 'Demo'\nreadme = 'README.md'\n"
        "license = 'MIT'\ndependencies = []\n\n"
        "[dependency-groups]\ndev = ['ruff', 'pytest', 'black', 'isort', 'bandit', 'codespell', 'mypy']\n"
        "\n[tool.ruff.format]\n" + extra
    )


def add_member(repo: Repo, path: str, name: str, tests: bool = True) -> None:
    repo.write(f"{path}/pyproject.toml", project_toml(name))
    pkg = name.replace("-", "_")
    repo.write(f"{path}/src/{pkg}/__init__.py", "VALUE = 1\n")
    repo.write(f"{path}/src/{pkg}/core.py", "def f():\n    return 1\n")
    if tests:
        repo.write(f"{path}/tests/test_{pkg}.py", "def test_ok():\n    assert True\n")


def install_tools(repo: Repo) -> None:
    for name in TOOLS:
        repo.tool(name, stdout="[]" if name == "ruff" else "")


def ruff_json(*files: str) -> str:
    """Canned `ruff check --output-format json` output with one F401 finding per file."""
    return json.dumps(
        [
            {"code": "F401", "message": "unused import", "filename": f, "location": {"row": 1, "column": 1}}
            for f in files
        ]
    )


def append(repo: Repo, rel: str, text: str) -> None:
    with (repo.root / rel).open("a", encoding="utf-8") as fh:
        fh.write(text)


def pytest_calls_by_scope(repo: Repo) -> list[str]:
    return sorted(c["cwd"] for c in repo.calls("pytest"))


def results(report: dict, provider: str) -> list[dict]:
    return [r for r in report["results"] if r["provider"] == provider]


NOT_FILES = {"check", "format", "json"}


def file_args(argv: list[str]) -> list[str]:
    """The paths a file-level tool was given: every argument that is neither a flag nor a subcommand."""
    return [a for a in argv if not a.startswith("-") and a not in NOT_FILES]


def tool_calls(repo: Repo, tool: str, sub: str | None = None) -> list[list[str]]:
    rows = [c["argv"] for c in repo.calls(tool)]
    return [a for a in rows if sub is None or (a and a[0] == sub)]


def commands(report: dict) -> list[tuple]:
    """(provider, scope, command) for every result, sorted: what ran, and where."""
    return sorted((r["provider"], r.get("scope") or ".", tuple(r.get("command") or ())) for r in report["results"])


FILE_LEVEL = ("ruff", "ruff-format", "black", "isort", "bandit", "codespell")
