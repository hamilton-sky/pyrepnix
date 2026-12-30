from __future__ import annotations

import sys

import pytest
from test_setup_apply import MARKER, calls, install_fake, snapshot

from pyrepnix.cli import main


class Terminal:
    def isatty(self) -> bool:
        return True


def _answers(monkeypatch, *answers: str) -> None:
    monkeypatch.setattr(sys, "stdin", Terminal())
    replies = iter(answers)

    def respond(prompt: str) -> str:
        print(prompt)
        return next(replies)

    monkeypatch.setattr("builtins.input", respond)


def test_picker_rejects_nonterminal(repo, capsys, monkeypatch) -> None:
    # A pipe has no terminal and still supports the ordinary preview workflow.
    monkeypatch.setattr(sys, "stdin", type("Pipe", (), {"isatty": lambda self: False})())
    before = snapshot(repo.root)
    assert main(["-C", str(repo.root), "setup", "--interactive"]) == 2
    assert "requires a terminal" in capsys.readouterr().err
    assert snapshot(repo.root) == before


def test_picker_previews_validated_selection_before_confirmation(repo, capsys, monkeypatch) -> None:
    repo.write("uv.lock", "version = 1")
    install_fake(repo)
    _answers(monkeypatch, "typo", "mypy", "n")
    before = snapshot(repo.root)
    assert main(["-C", str(repo.root), "setup", "--interactive"]) == 1
    out = capsys.readouterr()
    assert "Invalid tool selection" in out.err
    assert "mypy (recommended)" in out.out
    assert "[tool.mypy]" in out.out
    assert "Apply this plan?" in out.out
    assert snapshot(repo.root) == before


def test_picker_resolves_conflict_and_applies_only_confirmed_tools(repo, capsys, monkeypatch) -> None:
    repo.write("uv.lock", "version = 1")
    install_fake(repo)
    _answers(monkeypatch, "mypy pyright", "mypy", "yes")
    assert main(["-C", str(repo.root), "setup", "--interactive"]) == 0
    assert "do the same job" in capsys.readouterr().err
    assert calls(repo) == [["add", "--dev", "mypy"]]
    assert "[tool.mypy]" in (repo.root / "pyproject.toml").read_text()


@pytest.fixture
def targets(tmp_path, monkeypatch, repo):
    monkeypatch.setenv("PATH", "/nonexistent")
    result = []
    for name in ("one", "two"):
        target = type(repo)(tmp_path / name)
        target.write("pyproject.toml", '[project]\nname = "demo"\nversion = "1"\n')
        target.write("uv.lock", "version = 1")
        target.write("app.py", "pass\n")
        result.append(target)
    return result


def _sync(targets, *args: str) -> int:
    base = targets[0].root.parent
    return main(["-C", str(base), "sync", *(target.root.name for target in targets), *args])


def test_sync_preview_and_ci_are_read_only_with_no_installer(targets, capsys) -> None:
    before = [snapshot(target.root) for target in targets]
    assert _sync(targets, "--dry-run", "--select", "mypy") == 0
    text = capsys.readouterr().out
    assert str(targets[0].root) in text
    assert str(targets[1].root) in text
    assert "2 of 2" in text
    assert _sync(targets, "--ci", "--select", "mypy") == 1
    assert [snapshot(target.root) for target in targets] == before


def test_sync_applies_all_explicit_repositories_and_is_idempotent(targets, capsys) -> None:
    for repo in targets:
        install_fake(repo)
    assert _sync(targets, "--yes", "--select", "mypy") == 0
    for repo in targets:
        assert calls(repo) == [["add", "--dev", "mypy"]]
        assert MARKER in (repo.root / "pyproject.toml").read_text()
    assert _sync(targets, "--ci", "--select", "mypy") == 0
    assert "0 of 2" in capsys.readouterr().out


@pytest.mark.parametrize("broken", ["missing installer", "invalid config", "conflict", "not python", "missing"])
def test_sync_refuses_all_changes_when_any_target_is_invalid(targets, capsys, broken) -> None:
    first, second = targets
    install_fake(first)
    if broken != "missing installer":
        install_fake(second)
    if broken == "invalid config":
        second.write("pyrepnix.toml", "unknown = true")
    elif broken == "conflict":
        second.write("pyproject.toml", "[tool.mypy]\nx = 1\n[tool.pyright]\n")
        second.tool("pyright")
    elif broken == "not python":
        (second.root / "pyproject.toml").unlink()
        (second.root / "app.py").unlink()
    elif broken == "missing":
        second.root = second.root / "missing"
    before = snapshot(first.root)
    assert _sync(targets, "--yes", "--select", "mypy") == 2
    assert str(second.root.name) in capsys.readouterr().err
    assert snapshot(first.root) == before


def test_sync_decline_leaves_all_repositories_untouched(targets, monkeypatch) -> None:
    for repo in targets:
        install_fake(repo)
    before = [snapshot(target.root) for target in targets]
    _answers(monkeypatch, "no")
    assert _sync(targets, "--select", "mypy") == 1
    assert [snapshot(target.root) for target in targets] == before


def test_sync_aborts_before_first_write_if_later_repo_changes_during_prompt(targets, monkeypatch, capsys) -> None:
    for repo in targets:
        install_fake(repo)
    before = snapshot(targets[0].root)
    monkeypatch.setattr(sys, "stdin", Terminal())

    def confirm(_prompt):
        targets[1].write("uv.lock", "version = 2")
        return "yes"

    monkeypatch.setattr("builtins.input", confirm)
    assert _sync(targets, "--select", "mypy") == 2
    assert "changed since the preview" in capsys.readouterr().err
    assert snapshot(targets[0].root) == before


def test_sync_stops_at_first_failure_and_does_not_touch_later_repositories(targets, capsys) -> None:
    first, second = targets
    install_fake(first, exit_code=3)
    install_fake(second)
    before = snapshot(second.root)
    old = (first.root / "pyproject.toml").read_bytes()
    assert _sync(targets, "--yes", "--select", "mypy") == 2
    assert "sync stopped" in capsys.readouterr().err
    assert (first.root / "pyproject.toml").read_bytes() == old
    assert snapshot(second.root) == before


def test_sync_reports_hypothesis_prerequisite_drift_and_setup_plans_pytest(repo, capsys) -> None:
    import json

    repo.write(
        "pyproject.toml",
        '[project]\nname = "demo"\nversion = "1"\ndependencies = ["hypothesis"]\n'
        '[tool.pyrepnix.categories]\nproperty-testing = "required"\n',
    )
    repo.write(
        "tests/test_demo.py",
        "from hypothesis import given, strategies\n"
        "@given(strategies.integers())\ndef test_property(n):\n    assert n == n\n",
    )
    repo.write("uv.lock", "version = 1")
    before = snapshot(repo.root)
    assert main(["-C", str(repo.root), "setup", "--plan", "--format", "json", "--select", "hypothesis"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["packages"] == ["pytest"]
    assert set(plan["providers"]) == {"hypothesis", "pytest"}
    assert main(["-C", str(repo.root), "sync", ".", "--ci", "--select", "hypothesis"]) == 1
    assert snapshot(repo.root) == before


def test_sync_reports_manual_hypothesis_step_if_pytest_disabled(repo, capsys) -> None:
    repo.write(
        "pyproject.toml",
        '[project]\nname = "demo"\nversion = "1"\ndependencies = ["hypothesis"]\n'
        '[tool.pyrepnix.providers]\ndisable = ["pytest"]\n',
    )
    repo.write("tests/test_demo.py", "from hypothesis import given\n")
    before = snapshot(repo.root)
    assert main(["-C", str(repo.root), "sync", ".", "--ci", "--select", "hypothesis"]) == 1
    assert "enable the pytest provider" in capsys.readouterr().out
    assert snapshot(repo.root) == before


def test_sync_inapplicable_selection_is_not_drift(targets, capsys) -> None:
    before = [snapshot(target.root) for target in targets]
    assert _sync(targets, "--ci", "--select", "coverage") == 0
    out = capsys.readouterr().out
    assert "does not apply" in out
    assert "0 of 2" in out
    assert [snapshot(target.root) for target in targets] == before
