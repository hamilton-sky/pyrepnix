from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import load_config
from pyrepnix.repository.detect import detect_repository
from pyrepnix.setup import apply_plan, build_plan

MARKER = "# Added by pyrepnix setup"
BARE = """
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "demo"
version = "1.0.0"
dependencies = []
"""

FAKE_INSTALLER = """#!{python}
import json, os, stat, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "calls.log"), "a", encoding="utf-8") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write({stdout!r})
sys.stderr.write({stderr!r})
if {exit_code}:
    sys.exit({exit_code})
for name in sys.argv[1:]:
    if not name.startswith("-") and name != "add":
        path = os.path.join(here, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!{python}\\nimport sys\\nsys.exit(0)\\n")
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
"""


class Terminal:
    def __init__(self, answer: str | None, tty: bool = True) -> None:
        self.answer = answer
        self.tty = tty

    def isatty(self) -> bool:
        return self.tty

    def readline(self, *_: object) -> str:
        if self.answer is None:
            return ""
        answer, self.answer = self.answer, None
        return answer + "\n"


def install_fake(repo, name: str = "uv", stdout: str = "", stderr: str = "", exit_code: int = 0) -> Path:
    script = repo.root / ".venv" / "bin" / name
    script.write_text(
        FAKE_INSTALLER.format(python=sys.executable, stdout=stdout, stderr=stderr, exit_code=exit_code),
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return repo.root / ".venv" / "bin" / "calls.log"


def calls(repo) -> list[list[str]]:
    log = repo.root / ".venv" / "bin" / "calls.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def setup(repo, *args: str) -> int:
    return main(["--no-color", "-C", str(repo.root), "setup", *args])


@pytest.fixture
def uv_repo(repo):
    repo.write("uv.lock", "version = 1\n")
    return repo


def save(repo, capsys, name: str = "plan.json") -> Path:
    assert setup(repo, "--plan", "--format", "json") == 0
    path = repo.root.parent / name
    path.write_text(capsys.readouterr().out, encoding="utf-8")
    return path


def edit(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_saved_plan_applies_with_yes(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    path = save(uv_repo, capsys)
    old = (uv_repo.root / "pyproject.toml").read_bytes()
    assert setup(uv_repo, "--apply-plan", str(path), "--yes") == 0
    new = (uv_repo.root / "pyproject.toml").read_bytes()
    assert new.startswith(old)
    assert MARKER.encode() in new
    assert calls(uv_repo) == [["add", "--dev", "mypy", "pip-audit"]]


@pytest.mark.parametrize("changed", ["pyproject.toml", "uv.lock"])
def test_a_file_changed_after_saving_exits_2_naming_it(uv_repo, capsys, changed) -> None:
    install_fake(uv_repo)
    path = save(uv_repo, capsys)
    target = uv_repo.root / changed
    target.write_text(target.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    before = snapshot(uv_repo.root)
    assert setup(uv_repo, "--apply-plan", str(path), "--yes") == 2
    assert changed in capsys.readouterr().err
    assert snapshot(uv_repo.root) == before
    assert calls(uv_repo) == []


def test_an_env_file_that_appeared_after_saving_exits_2_naming_it(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    path = save(uv_repo, capsys)
    (uv_repo.root / "poetry.lock").write_text("", encoding="utf-8")
    assert setup(uv_repo, "--apply-plan", str(path), "--yes") == 2
    assert "poetry.lock" in capsys.readouterr().err
    assert calls(uv_repo) == []


def test_an_env_file_that_vanished_after_saving_exits_2_naming_it(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    path = save(uv_repo, capsys)
    (uv_repo.root / "uv.lock").unlink()
    assert setup(uv_repo, "--apply-plan", str(path), "--yes") == 2
    assert "uv.lock" in capsys.readouterr().err
    assert calls(uv_repo) == []


def _refused(uv_repo, path: Path, capsys) -> None:
    before = snapshot(uv_repo.root)
    assert setup(uv_repo, "--apply-plan", str(path), "--yes") == 2
    assert capsys.readouterr().err.startswith("pyrepnix:")
    assert snapshot(uv_repo.root) == before
    assert calls(uv_repo) == []


def test_a_missing_file_is_refused(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    _refused(uv_repo, uv_repo.root.parent / "nope.json", capsys)


def test_invalid_json_is_refused(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    path = uv_repo.root.parent / "bad.json"
    path.write_text("not { json", encoding="utf-8")
    _refused(uv_repo, path, capsys)


def test_a_json_value_that_is_not_an_object_is_refused(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    path = uv_repo.root.parent / "list.json"
    path.write_text("[]", encoding="utf-8")
    _refused(uv_repo, path, capsys)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(kind="other"),
        lambda d: d.update(schemaVersion=2),
        lambda d: d.update(schemaVersion=True),
        lambda d: d.update(root="/somewhere/else"),
        lambda d: d.update(select=[1]),
        lambda d: d.update(select="mypy"),
        lambda d: d.update(files=[]),
        lambda d: d.update(files={"../outside": "0"}),
        lambda d: d["files"].update({"uv.lock": 5}),
        lambda d: d.pop("files"),
    ],
)
def test_a_malformed_plan_is_refused(uv_repo, capsys, change) -> None:
    install_fake(uv_repo)
    path = save(uv_repo, capsys)
    edit(path, change)
    _refused(uv_repo, path, capsys)


def test_an_edited_install_argv_is_refused_and_never_runs(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    evil = install_fake(uv_repo, name="evil")
    path = save(uv_repo, capsys)
    edit(path, lambda d: d["install"].update(argv=["evil", "x"]))
    _refused(uv_repo, path, capsys)
    assert not evil.exists()


def test_an_edited_section_text_is_refused(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    path = save(uv_repo, capsys)
    edit(path, lambda d: d["sections"][0].update(text="[tool.mypy]\nx = 1\n"))
    _refused(uv_repo, path, capsys)


def test_off_a_terminal_without_yes_exits_2(uv_repo, capsys, monkeypatch) -> None:
    install_fake(uv_repo)
    path = save(uv_repo, capsys)
    monkeypatch.setattr(sys, "stdin", Terminal(None, tty=False))
    before = snapshot(uv_repo.root)
    assert setup(uv_repo, "--apply-plan", str(path)) == 2
    assert snapshot(uv_repo.root) == before
    assert calls(uv_repo) == []


def test_a_saved_select_is_replayed(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    assert setup(uv_repo, "--plan", "--format", "json", "--select", "mypy") == 0
    path = uv_repo.root.parent / "sel.json"
    path.write_text(capsys.readouterr().out, encoding="utf-8")
    assert setup(uv_repo, "--apply-plan", str(path), "--yes") == 0
    assert calls(uv_repo) == [["add", "--dev", "mypy"]]


@pytest.mark.parametrize("other", [["--plan"], ["--select", "mypy"]])
def test_apply_plan_with_plan_or_select_is_an_argparse_error(uv_repo, other) -> None:
    with pytest.raises(SystemExit) as exit_info:
        setup(uv_repo, "--apply-plan", "x.json", *other)
    assert exit_info.value.code == 2


def test_format_without_plan_is_still_an_argparse_error(uv_repo) -> None:
    with pytest.raises(SystemExit) as exit_info:
        setup(uv_repo, "--apply-plan", "x.json", "--format", "json")
    assert exit_info.value.code == 2


def test_a_new_pyproject_gets_the_umask_mode_and_no_leading_blank_line(uv_repo) -> None:
    install_fake(uv_repo)
    (uv_repo.root / "pyproject.toml").unlink(missing_ok=True)
    assert setup(uv_repo, "--select", "black", "--yes") == 0
    created = uv_repo.root / "pyproject.toml"
    import os

    mask = os.umask(0)
    os.umask(mask)
    assert stat.S_IMODE(created.stat().st_mode) == 0o666 & ~mask
    assert created.read_text(encoding="utf-8").startswith(MARKER)


def test_an_empty_select_is_an_argparse_error(uv_repo) -> None:
    with pytest.raises(SystemExit) as exit_info:
        setup(uv_repo, "--plan", "--select", ",")
    assert exit_info.value.code == 2


def test_conflicts_exit_2_even_when_there_is_nothing_to_add(uv_repo, capsys) -> None:
    ctx = detect_repository(uv_repo.root)
    config = load_config(uv_repo.root, ctx.pyproject)
    plan = build_plan(ctx, config, None)
    plan.packages, plan.sections = [], []
    plan.conflicts = [{"providers": ["mypy", "pyright"], "reason": "both type checkers"}]
    before = snapshot(uv_repo.root)
    assert apply_plan(ctx, config, plan, yes=True, render=lambda _: "") == 2
    assert snapshot(uv_repo.root) == before
    assert "Nothing left to add." not in capsys.readouterr().out
