from __future__ import annotations

import json
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from pyrepnix.cli import main

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git on the PATH")

PYPROJECT = """
[build-system]
requires = ['hatchling']
build-backend = 'hatchling.build'

[project]
name = 'demo'
version = '1.0.0'
description = 'Demo'
readme = 'README.md'
license = 'MIT'
dependencies = []

[dependency-groups]
dev = ['ruff', 'pytest', 'black', 'isort', 'bandit', 'codespell']

[tool.ruff.format]
"""
WORKSPACE = PYPROJECT + "\n[tool.uv.workspace]\nmembers = ['packages/*']\n"
TOOLS = ("ruff", "black", "isort", "bandit", "codespell", "pytest")
TEST = "def test_ok():\n    assert True\n"


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


class Repo:
    def __init__(self, root: Path, log: Path) -> None:
        self.root = root
        self.log = log
        (root / ".venv" / "bin").mkdir(parents=True)
        for name in TOOLS:
            script = root / ".venv" / "bin" / name
            script.write_text(
                f"#!{sys.executable}\n"
                "import json, os, sys\n"
                f"with open({str(log)!r}, 'a', encoding='utf-8') as fh:\n"
                f"    fh.write(json.dumps([{name!r}, sys.argv[1:], os.path.realpath(os.getcwd())]) + '\\n')\n"
                f"sys.stdout.write({'[]' if name == 'ruff' else ''!r})\n",
                encoding="utf-8",
            )
            script.chmod(script.stat().st_mode | stat.S_IEXEC)

    def write(self, rel: str, text: str = "X = 1\n") -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self) -> None:
        self.write(".gitignore", ".venv/\n__pycache__/\n")
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.name", "Test")
        git(self.root, "config", "user.email", "test@example.com")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "initial")

    def calls(self, tool: str, sub: str | None = None) -> list[list[str]]:
        rows = [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        return [argv for name, argv, _ in rows if name == tool and (sub is None or argv[:1] == [sub])]

    def scopes_run(self) -> list[str]:
        rows = [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        root = str(self.root.resolve())
        return sorted(Path(cwd).relative_to(root).as_posix() for name, _, cwd in rows if name == "pytest")

    def run(self, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
        self.log.unlink(missing_ok=True)
        capsys.readouterr()
        try:
            code = main(["--no-color", "-C", str(self.root), *args])
        except SystemExit as stop:
            code = int(stop.code or 0)
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    def json(self, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict]:
        code, out, err = self.run(capsys, *args, "--format", "json")
        assert out.strip(), err
        return code, json.loads(out)


def make_single(tmp_path: Path) -> Repo:
    repo = Repo(tmp_path / "repo", tmp_path / "calls.jsonl")
    repo.write("pyproject.toml", PYPROJECT)
    repo.write("README.md", "# demo\n")
    repo.write("CHANGELOG.md", "# Changelog\n")
    repo.write("src/demo/__init__.py", "VALUE = 1\n")
    repo.write("src/demo/other.py", "VALUE = 2\n")
    repo.write("tests/test_demo.py", TEST)
    repo.commit()
    return repo


def make_workspace(tmp_path: Path) -> Repo:
    repo = Repo(tmp_path / "repo", tmp_path / "calls.jsonl")
    repo.write("pyproject.toml", WORKSPACE)
    repo.write("README.md", "# demo\n")
    repo.write("CHANGELOG.md", "# Changelog\n")
    repo.write("src/demo/__init__.py", "VALUE = 1\n")
    repo.write("tests/test_root.py", TEST)
    for member in ("a", "b"):
        repo.write(f"packages/{member}/pyproject.toml", f"[project]\nname = 'pkg-{member}'\nversion = '1'\n")
        repo.write(f"packages/{member}/src/{member}/__init__.py", "VALUE = 1\n")
        repo.write(f"packages/{member}/src/{member}/core.py", "def f():\n    return 1\n")
        repo.write(f"packages/{member}/tests/test_{member}.py", TEST)
    repo.commit()
    return repo


def result(report: dict, provider: str) -> dict:
    [found] = [r for r in report["results"] if r["provider"] == provider]
    return found


def test_edit_gives_each_file_level_provider_only_that_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_single(tmp_path)
    repo.write("src/demo/__init__.py", "VALUE = 3\n")
    repo.write("tests/test_demo.py", TEST + "\n")
    (repo.root / "src/demo/other.py").unlink()
    code, report = repo.json(capsys, "check", "--changed")
    assert code == 0
    changed = "src/demo/__init__.py"
    assert repo.calls("ruff", "check") == [
        [
            "check",
            "--output-format",
            "json",
            "--no-fix",
            "--exit-zero",
            "--force-exclude",
            changed,
            "tests/test_demo.py",
        ]
    ]
    assert repo.calls("ruff", "format") == [["format", "--check", "--force-exclude", changed, "tests/test_demo.py"]]
    assert repo.calls("codespell") == [[changed, "tests/test_demo.py"]]
    assert repo.calls("bandit") == [["-f", "json", "-q", changed]]
    assert result(report, "ruff")["command"][-2:] == [changed, "tests/test_demo.py"]
    for tool in ("ruff", "black", "isort", "bandit", "codespell"):
        assert all("src/demo/other.py" not in argv for argv in repo.calls(tool))


def test_dash_leading_file_names_are_not_read_as_options(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_single(tmp_path)
    repo.write("--version.py")
    repo.write("-w.py")
    code, _ = repo.json(capsys, "check", "--changed")
    assert code == 0
    for tool, sub in (("ruff", "check"), ("ruff", "format"), ("black", None), ("isort", None), ("codespell", None)):
        [argv] = repo.calls(tool, sub)
        assert argv[-2:] == ["./--version.py", "./-w.py"], (tool, argv)


def test_without_changed_every_command_is_unchanged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_single(tmp_path)
    repo.write("src/demo/__init__.py", "VALUE = 3\n")
    code, _ = repo.json(capsys, "check")
    assert code == 0
    assert repo.calls("ruff", "check") == [["check", "--output-format", "json", "--no-fix", "--exit-zero", "."]]
    assert repo.calls("ruff", "format") == [["format", "--check", "."]]
    assert repo.calls("black") == [["--check", "."]]
    assert repo.calls("isort") == [["--check-only", "."]]
    assert repo.calls("codespell") == [[]]
    assert repo.calls("bandit") == [["-r", "src", "-f", "json", "-q"]]


def test_readme_alone_skips_python_providers(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_single(tmp_path)
    repo.write("README.md", "# demo\n\nmore\n")
    code, report = repo.json(capsys, "check", "--changed")
    assert code == 0
    ruff = result(report, "ruff")
    assert ruff["status"] == "skipped" and "no changed file matches" in ruff["message"]
    assert result(report, "codespell")["status"] == "pass"
    assert repo.calls("ruff") == [] and repo.calls("bandit") == []
    code, out, _ = repo.run(capsys, "check", "--changed")
    assert code == 0
    lines = out.splitlines()
    [at] = [i for i, line in enumerate(lines) if "Ruff " in line and "skipped" in line and "formatter" not in line]
    assert "no changed file matches Ruff" in lines[at + 1]


def test_bandit_gets_no_test_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_single(tmp_path)
    repo.write("tests/test_demo.py", TEST + "\n")
    code, report = repo.json(capsys, "check", "--changed")
    assert code == 0
    assert result(report, "bandit")["status"] == "skipped"
    assert repo.calls("bandit") == []
    assert repo.calls("ruff", "check")[0][-1] == "tests/test_demo.py"


def test_deleted_file_is_passed_to_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_single(tmp_path)
    (repo.root / "src/demo/other.py").unlink()
    code, report = repo.json(capsys, "check", "--changed")
    assert code == 0
    assert result(report, "ruff")["status"] == "skipped"
    for tool in ("ruff", "black", "isort", "bandit", "codespell"):
        assert repo.calls(tool) == []


@pytest.mark.parametrize("flag", ["--write-baseline", "--prune-baseline"])
def test_changed_with_baseline_writing_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str) -> None:
    repo = make_single(tmp_path)
    code, _, err = repo.run(capsys, "check", "--changed", flag)
    assert code == 2 and err.strip()
    assert not (repo.root / ".pyrepnix-baseline.json").exists()
    assert repo.calls("ruff") == [] and repo.calls("pytest") == []


def test_bad_base_and_option_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_single(tmp_path)
    for args in (["--changed", "-x"], ["--changed=nope"], ["--changed=--output=evil"]):
        code, _, err = repo.run(capsys, "check", *args)
        assert code == 2 and "pyrepnix:" in err, args
        assert repo.calls("pytest") == [] and repo.calls("ruff") == []


def test_outside_a_git_work_tree_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = Repo(tmp_path / "repo", tmp_path / "calls.jsonl")
    repo.write("pyproject.toml", PYPROJECT)
    repo.write("src/demo/__init__.py", "VALUE = 1\n")
    code, _, err = repo.run(capsys, "check", "--changed")
    assert code == 2 and "pyrepnix:" in err
    assert repo.calls("pytest") == [] and repo.calls("ruff") == []


def test_root_config_change_runs_everything_on_dot(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_workspace(tmp_path)
    repo.write("ruff.toml", "line-length = 100\n")
    repo.run(capsys, "check", "--format", "json")
    plain = {t: sorted(repo.calls(t)) for t in ("ruff", "black", "isort", "bandit", "codespell")}
    code, report = repo.json(capsys, "check", "--changed")
    assert code == 0
    assert repo.scopes_run() == [".", "packages/a", "packages/b"]
    assert {t: sorted(repo.calls(t)) for t in plain} == plain
    assert repo.calls("ruff", "check")[0][-1] == "."
    assert all(r["status"] != "skipped" for r in report["results"])


def test_bar_workspace_changed_one_member(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = make_workspace(tmp_path)
    code, audit = repo.json(capsys, "audit")
    assert code == 0 and len(audit["scopes"]) == 3
    core = "packages/a/src/a/core.py"
    repo.write(core, "def f():\n    return 2\n")
    code, report = repo.json(capsys, "check", "--changed")
    assert code == 0
    assert result(report, "ruff")["command"][-1] == core
    assert [c for c in result(report, "ruff")["command"] if c.endswith(".py")] == [core]
    scopes = sorted(r["scope"] for r in report["results"] if r["provider"] == "pytest")
    assert scopes == [".", "packages/a"]


def test_preview_names_expanding_config_and_uses_history_without_execution(tmp_path, capsys):
    repo = make_single(tmp_path)
    repo.write("pyproject.toml", PYPROJECT + "\n# comment only\n")
    code, actual = repo.json(capsys, "check", "lint", "--changed")
    assert code == 0 and actual["inputs"]["expandedBy"] == ["pyproject.toml"]
    ruff = result(actual, "ruff")
    assert ruff["command"][-1] == "." and "pyproject.toml" in ruff["reason"]
    saved = tmp_path / "before.json"
    saved.write_text(json.dumps(actual))
    args = ("check", "lint", "--plan", "--changed", "--history", str(saved))
    code, plan = repo.json(capsys, *args)
    assert code == 0 and not repo.log.exists()
    assert plan["expandedBy"] == ["pyproject.toml"]
    task = next(t for t in plan["tasks"] if t["provider"] == "ruff")
    assert task["reason"] == ruff["reason"] and task["scope"] == "."
    assert task["estimatedDurationMs"] == ruff["durationMs"]
    code, output, _ = repo.run(capsys, *args)
    assert code == 0 and "pyproject.toml" in output and not repo.log.exists()
    saved.write_text("invalid")
    assert repo.run(capsys, *args)[0] == 2 and not repo.log.exists()


def test_repository_identity_is_pre_run_and_includes_untracked_contents(tmp_path, capsys, monkeypatch):
    repo = make_single(tmp_path)
    monkeypatch.setenv("PYREPNIX_CI_QUEUE_MS", "314")
    monkeypatch.setenv("PYREPNIX_CI_EXECUTION_MS", "20")
    monkeypatch.setenv("MY_SECRET", "do-not-include")
    code, report = repo.json(capsys, "check", "lint")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo.root, text=True).strip()
    assert code == 0 and report["repository"]["revision"] == revision
    assert report["repository"]["dirty"] is False and report["repository"]["dirtyFingerprint"] is None
    assert report["environment"]["ciTiming"] == {"queueMs": 314, "executionMs": 20}
    assert "do-not-include" not in json.dumps(report)
    assert "python" in report["environment"] and report["summary"]["durationMs"] >= 0
    repo.write("new.txt", "foo")
    _, first = repo.json(capsys, "check", "lint", "--changed")
    assert not result(first, "ruff")["executed"] and result(first, "ruff")["available"]
    fingerprint = first["repository"]["dirtyFingerprint"]
    assert fingerprint and first["repository"]["dirty"]
    assert repo.json(capsys, "check", "lint")[1]["repository"]["dirtyFingerprint"] == fingerprint
    repo.write("new.txt", "bar")
    assert repo.json(capsys, "check", "lint")[1]["repository"]["dirtyFingerprint"] != fingerprint


def test_preview_scope_selection_and_unsafe_combinations(tmp_path, capsys):
    repo = make_workspace(tmp_path)
    repo.write("packages/a/src/a/core.py")
    code, data = repo.json(capsys, "check", "tests", "--changed", "--plan")
    assert code == 0 and [t["scope"] for t in data["tasks"]] == [".", "packages/a"]
    for args in (
        ["--plan", "--write-baseline"],
        ["--plan", "--format", "sarif"],
        ["--history", "file.json"],
        ["--isolated-imports", "--changed"],
        ["--isolated-imports", "--prune-baseline"],
    ):
        assert repo.run(capsys, "check", *args)[0] == 2
    assert not repo.log.exists()


def test_unfamiliar_root_config_keeps_full_scope(tmp_path, capsys):
    repo = make_single(tmp_path)
    repo.write("company-style.toml", "# configuration")
    code, report = repo.json(capsys, "check", "lint", "--changed")
    assert code == 0 and report["inputs"]["expandedBy"] == ["company-style.toml"]
    assert repo.calls("ruff", "check")[0][-1] == "."
