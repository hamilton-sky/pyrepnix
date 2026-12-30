from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import load_config
from pyrepnix.repository.detect import detect_repository
from pyrepnix.setup import PlannedSection, apply_plan, build_plan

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


def test_n_and_eof_on_a_terminal_exit_1_and_change_nothing(uv_repo, monkeypatch, capsys) -> None:
    install_fake(uv_repo)
    before = snapshot(uv_repo.root)
    for answer in ("n", "", "maybe", None):
        monkeypatch.setattr(sys, "stdin", Terminal(answer))
        assert setup(uv_repo) == 1
        assert snapshot(uv_repo.root) == before
    assert "Apply this plan? [y/N]" in capsys.readouterr().out


@pytest.mark.parametrize("answer", ["y", "YES", "Yes"])
def test_y_on_a_terminal_applies(uv_repo, monkeypatch, answer) -> None:
    install_fake(uv_repo)
    monkeypatch.setattr(sys, "stdin", Terminal(answer))
    assert setup(uv_repo) == 0
    assert MARKER in (uv_repo.root / "pyproject.toml").read_text(encoding="utf-8")
    assert len(calls(uv_repo)) == 1


def test_off_a_terminal_without_yes_exits_2_and_changes_nothing(uv_repo, monkeypatch, capsys) -> None:
    install_fake(uv_repo)
    monkeypatch.setattr(sys, "stdin", Terminal(None, tty=False))
    before = snapshot(uv_repo.root)
    assert setup(uv_repo) == 2
    assert "--yes" in capsys.readouterr().err
    assert snapshot(uv_repo.root) == before


def test_yes_appends_exactly_the_planned_sections_and_keeps_old_bytes(uv_repo) -> None:
    install_fake(uv_repo)
    old = (uv_repo.root / "pyproject.toml").read_bytes()
    assert setup(uv_repo, "--yes") == 0
    new = (uv_repo.root / "pyproject.toml").read_bytes()
    assert new.startswith(old)
    appended = new[len(old) :].decode()
    assert appended == f'\n{MARKER}\n[tool.mypy]\nfiles = ["src"]\n\n[tool.ruff.format]\n'
    assert calls(uv_repo) == [["add", "--dev", "mypy", "pip-audit"]]


def test_yes_adds_a_newline_when_the_file_does_not_end_with_one(uv_repo) -> None:
    install_fake(uv_repo)
    path = uv_repo.root / "pyproject.toml"
    old = path.read_bytes().rstrip(b"\n")
    path.write_bytes(old)
    assert setup(uv_repo, "--yes") == 0
    new = path.read_bytes()
    assert new.startswith(old + b"\n\n" + MARKER.encode())


def test_an_existing_section_is_never_duplicated(uv_repo) -> None:
    install_fake(uv_repo)
    path = uv_repo.root / "pyproject.toml"
    path.write_text(path.read_text(encoding="utf-8") + "\n[tool.mypy]\nstrict = true\n", encoding="utf-8")
    old = path.read_bytes()
    assert setup(uv_repo, "--yes") == 0
    new = path.read_bytes()
    assert new.startswith(old)
    assert new.decode().count("[tool.mypy]") == 1
    assert new.decode().count("[tool.ruff.format]") == 1


def test_a_conflict_exits_2_and_changes_nothing(uv_repo, capsys) -> None:
    uv_repo.write("pyproject.toml", BARE + '\n[dependency-groups]\ndev = ["ruff"]\n\n[tool.ruff.format]\n')
    install_fake(uv_repo)
    before = snapshot(uv_repo.root)
    assert setup(uv_repo, "--yes", "--select", "black") == 2
    assert "black" in capsys.readouterr().err
    assert snapshot(uv_repo.root) == before


def test_a_missing_installer_exits_2_and_changes_nothing(uv_repo, capsys) -> None:
    before = snapshot(uv_repo.root)
    assert setup(uv_repo, "--yes") == 2
    assert "uv" in capsys.readouterr().err
    assert snapshot(uv_repo.root) == before


def test_pip_needs_the_virtual_environments_python(repo, capsys) -> None:
    before = snapshot(repo.root)
    assert setup(repo, "--yes") == 2
    assert "python" in capsys.readouterr().err
    assert snapshot(repo.root) == before


def test_pip_installs_with_the_virtual_environments_python(repo) -> None:
    install_fake(repo, "python")
    assert setup(repo, "--yes") == 0
    assert calls(repo) == [["-m", "pip", "install", "mypy", "pip-audit"]]


def test_an_invalid_append_exits_2_and_changes_nothing(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    ctx = detect_repository(uv_repo.root)
    config = load_config(uv_repo.root, ctx.pyproject)
    plan = build_plan(ctx, config, None)
    plan.sections = [PlannedSection("mypy", "tool.mypy", "[tool.mypy\n")]
    before = snapshot(uv_repo.root)
    assert apply_plan(ctx, config, plan, yes=True, render=lambda _: "") == 2
    assert "TOML" in capsys.readouterr().err
    assert snapshot(uv_repo.root) == before


def test_a_section_that_changes_an_existing_value_exits_2(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    path = uv_repo.root / "pyproject.toml"
    path.write_text(path.read_text(encoding="utf-8") + '\n[tool]\nmypy = "x"\n', encoding="utf-8")
    ctx = detect_repository(uv_repo.root)
    config = load_config(uv_repo.root, ctx.pyproject)
    plan = build_plan(ctx, config, None)
    plan.sections = [PlannedSection("mypy", "tool.mypy", "[tool.mypy]\n")]
    plan.conflicts = []
    before = snapshot(uv_repo.root)
    assert apply_plan(ctx, config, plan, yes=True, render=lambda _: "") == 2
    assert snapshot(uv_repo.root) == before


def test_a_symlinked_pyproject_is_refused(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    real = uv_repo.root / "real.toml"
    path = uv_repo.root / "pyproject.toml"
    real.write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to(real)
    before = real.read_bytes()
    assert setup(uv_repo, "--yes") == 2
    assert "symlink" in capsys.readouterr().err
    assert real.read_bytes() == before
    assert path.is_symlink()
    assert calls(uv_repo) == []


def test_a_failing_installer_exits_2_with_its_output(uv_repo, capsys) -> None:
    install_fake(uv_repo, stdout="resolver said no\n", stderr="network is down\n", exit_code=3)
    old = (uv_repo.root / "pyproject.toml").read_bytes()
    assert setup(uv_repo, "--yes") == 2
    captured = capsys.readouterr()
    assert "resolver said no" in captured.err + captured.out
    assert "network is down" in captured.err + captured.out
    assert "Rolled back" in captured.err
    assert "virtual environment" in captured.err
    assert (uv_repo.root / "pyproject.toml").read_bytes() == old


def test_hatch_prints_the_manual_step_and_exits_0(repo, capsys) -> None:
    repo.write("hatch.toml", "[envs.default]\n")
    assert setup(repo, "--yes") == 0
    out = capsys.readouterr().out
    assert "Hatch" in out
    assert MARKER in (repo.root / "pyproject.toml").read_text(encoding="utf-8")


def test_nothing_to_add_does_not_prompt(uv_repo, monkeypatch, capsys) -> None:
    uv_repo.write(
        "pyproject.toml",
        BARE
        + '\n[dependency-groups]\ndev = ["mypy", "ruff", "pytest", "pip-audit"]\n\n'
        + '[tool.mypy]\nstrict = true\n\n[tool.ruff.format]\nquote-style = "double"\n',
    )
    install_fake(uv_repo, "mypy")
    install_fake(uv_repo, "pip-audit")
    install_fake(uv_repo, "ruff")
    install_fake(uv_repo, "pytest")
    monkeypatch.setattr(sys, "stdin", Terminal(None))
    before = snapshot(uv_repo.root)
    assert setup(uv_repo) == 0
    assert "Nothing left to add." in capsys.readouterr().out
    assert snapshot(uv_repo.root) == before


def test_round_trip_leaves_nothing_to_add(uv_repo, capsys) -> None:
    install_fake(uv_repo)
    assert setup(uv_repo, "--plan", "--format", "json") == 0
    first = json.loads(capsys.readouterr().out)
    assert set(first["packages"]) == {"mypy", "pip-audit"}
    assert {s["table"] for s in first["sections"]} == {"tool.mypy", "tool.ruff.format"}
    assert setup(uv_repo, "--yes") == 0
    capsys.readouterr()
    assert setup(uv_repo, "--plan", "--format", "json") == 0
    second = json.loads(capsys.readouterr().out)
    assert second["nothingToAdd"] is True


def test_a_failing_installer_removes_an_unchanged_new_pyproject(uv_repo, capsys) -> None:
    install_fake(uv_repo, exit_code=3)
    path = uv_repo.root / "pyproject.toml"
    path.unlink()
    assert setup(uv_repo, "--yes", "--select", "mypy") == 2
    assert not path.exists()
    assert "Rolled back" in capsys.readouterr().err


def test_a_failing_installer_that_edits_project_files_preserves_all_edits(uv_repo, capsys) -> None:
    installer = uv_repo.root / ".venv" / "bin" / "uv"
    installer.write_text(
        f"#!{sys.executable}\n"
        "from pathlib import Path\n"
        "project = Path('pyproject.toml')\n"
        "project.write_bytes(project.read_bytes() + b'\\n# concurrent edit\\n')\n"
        "Path('uv.lock').write_text('version = 2\\n')\n"
        "raise SystemExit(3)\n"
    )
    installer.chmod(installer.stat().st_mode | stat.S_IEXEC)
    assert setup(uv_repo, "--yes", "--select", "mypy") == 2
    text = (uv_repo.root / "pyproject.toml").read_text()
    assert MARKER in text
    assert "# concurrent edit" in text
    assert (uv_repo.root / "uv.lock").read_text() == "version = 2\n"
    err = capsys.readouterr().err
    assert "Could not safely roll back" in err
    assert "[tool.mypy]" in err
    assert "uv.lock" in err


@pytest.mark.parametrize("failure", ["timeout", "spawn", "interrupt"])
def test_interrupted_installer_rolls_back_sections(uv_repo, monkeypatch, capsys, failure) -> None:
    from pyrepnix.runners.command import CommandResult

    install_fake(uv_repo)
    path = uv_repo.root / "pyproject.toml"
    before = path.read_bytes()

    def fail(args, cwd, timeout):
        if failure == "interrupt":
            raise KeyboardInterrupt
        return CommandResult(
            args,
            "",
            "",
            None,
            1,
            timed_out=failure == "timeout",
            spawn_error="cannot start" if failure == "spawn" else None,
        )

    monkeypatch.setattr("pyrepnix.setup.run_command", fail)
    assert setup(uv_repo, "--yes") == 2
    assert path.read_bytes() == before
    assert "Rolled back" in capsys.readouterr().err


def test_an_edit_during_confirmation_prevents_install_and_append(uv_repo, monkeypatch, capsys) -> None:
    install_fake(uv_repo)
    path = uv_repo.root / "pyproject.toml"
    old = path.read_bytes()
    monkeypatch.setattr(sys, "stdin", Terminal(None))

    def confirm(_):
        uv_repo.write("uv.lock", "version = 2\n")
        return "yes"

    monkeypatch.setattr("builtins.input", confirm)
    assert setup(uv_repo) == 2
    assert "uv.lock changed" in capsys.readouterr().err
    assert calls(uv_repo) == []
    assert path.read_bytes() == old


@pytest.mark.parametrize(
    ("provider", "mutation", "reason"),
    [
        ("pip-audit", "project.unlink()", "installer removed pyproject.toml"),
        (
            "black",
            "project.write_bytes(project.read_bytes().replace(b'[tool.black]', b'[tool]\\nblack = false'))",
            "installer changed [tool.black]",
        ),
    ],
)
def test_successful_installer_damaging_pyproject_requires_recovery(uv_repo, capsys, provider, mutation, reason) -> None:
    installer = uv_repo.root / ".venv" / "bin" / "uv"
    installer.write_text(
        f"#!{sys.executable}\nfrom pathlib import Path\nproject = Path('pyproject.toml')\n{mutation}\n"
    )
    installer.chmod(installer.stat().st_mode | stat.S_IEXEC)
    assert setup(uv_repo, "--yes", "--select", provider) == 2
    diagnostic = capsys.readouterr().err
    assert reason in diagnostic
    assert "saved original state" in diagnostic
