from __future__ import annotations

import json
import subprocess
import sys

import pytest

from pyrepnix.cli import main
from pyrepnix.incremental import select


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "tests@example.org")
    git(root, "config", "user.name", "Example")
    git(root, "config", "commit.gpgsign", "false")
    (root / "app.py").write_text("ok = True\n")
    config = '[[custom-checks]]\nid="demo"\ncategory="lint"\ncommand=' + json.dumps(
        [sys.executable, "-c", "import sys;sys.exit(int('False' in open('app.py').read()))"]
    )
    (root / "pyrepnix.toml").write_text(config)
    git(root, "add", ".")
    git(root, "commit", "-qm", "initial")
    return root


def test_incremental_lifecycle(project, capsys):
    def run(*options, expected=0):
        code = main(["-C", str(project), "check", "lint", "--incremental", "--format", "json", *options])
        output = capsys.readouterr()
        assert code == expected, output
        return json.loads(output.out)

    initial = git(project, "rev-parse", "HEAD")
    assert run("--plan")["incremental"]["base"] is None
    assert run()["inputs"]["incremental"]["base"] is None
    assert run("--plan")["incremental"]["base"] == initial
    source = project / "app.py"
    source.write_text("ok = False\n")
    assert run(expected=1)["inputs"]["changed"] == ["app.py"]
    git(project, "commit", "-qam", "bad")
    run(expected=1)
    assert run("--plan")["incremental"]["base"] == initial
    source.write_text("ok = 1\n")
    run()
    assert run("--plan")["incremental"]["base"] == initial
    git(project, "commit", "-qam", "fixed")
    run()
    assert run("--plan")["incremental"]["base"] == git(project, "rev-parse", "HEAD")


def test_full_fallback(project, tmp_path, monkeypatch):
    def selection():
        return select(project, "lint", False, True)

    first = selection()
    first.record(project)
    assert selection().paths == []
    assert select(project, "tests", False, True).paths is None
    assert select(project, "lint", True, True).paths is None
    for filename in ("requirements.txt", "conftest.py", "setup.py", "__init__.py"):
        path = project / filename
        path.touch()
        assert selection().paths is None
        path.unlink()
    git(project, "mv", "app.py", "new.py")
    assert selection().paths is None
    git(project, "mv", "new.py", "app.py")
    assert first.checkpoint
    first.checkpoint.write_text("f" * 40)
    assert selection().paths is None
    first.checkpoint.write_text("--help")
    assert selection().paths is None
    monkeypatch.setenv("XDG_CACHE_HOME", str(project / "cache"))
    assert selection().checkpoint is None
    assert select(tmp_path, None, False, False).paths is None


@pytest.mark.parametrize("option", ["--write-baseline", "--record", "--changed", "--policy=p.toml", "--plugin=x"])
def test_incompatible_selection(option):
    with pytest.raises(SystemExit, match="2"):
        main(["check", "--incremental", option])


def test_redaction_snapshots_environment_once_per_report(monkeypatch):
    from pyrepnix.core import redaction

    values = iter([["confidential-one"], ["confidential-two"]])
    monkeypatch.setattr(redaction, "_environment_secrets", lambda: next(values))
    for name in ("confidential-one", "confidential-two"):
        payload = {"items": [{"message": name, "command": ["echo", name]} for _ in range(10)]}
        assert name not in json.dumps(redaction.redact_data(payload))


def test_ignored_inputs_and_unreliable_index_prevent_reuse(project):
    (project / ".gitignore").write_text("generated.py\n")
    git(project, "add", ".gitignore")
    git(project, "commit", "-qm", "ignore")
    select(project, None, False, True).record(project)
    assert select(project, None, False, True).paths == []
    generated = project / "generated.py"
    generated.write_text("broken = (")
    assert select(project, None, False, True).paths is None
    generated.unlink()
    git(project, "update-index", "--assume-unchanged", "app.py")
    assert select(project, None, False, True).paths is None
