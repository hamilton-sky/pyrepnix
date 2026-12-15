from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from pyrepnix.repository import changes
from pyrepnix.repository.changes import ChangedFilesError, changed_files

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git on the PATH")


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)  # noqa: S607


def init(root: Path, *, commit: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "commit.gpgsign", "false")
    if commit:
        (root / "base.txt").write_text("base\n", encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "base")
    return root


def test_unstaged_staged_and_untracked_are_returned(tmp_path: Path) -> None:
    root = init(tmp_path)
    (root / "base.txt").write_text("edited\n", encoding="utf-8")
    (root / "staged.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "staged.py")
    (root / "new.py").write_text("y = 2\n", encoding="utf-8")
    assert changed_files(root) == ["base.txt", "new.py", "staged.py"]


def test_ignored_file_is_not_returned(tmp_path: Path) -> None:
    root = init(tmp_path)
    (root / ".gitignore").write_text("skip.log\n", encoding="utf-8")
    git(root, "add", ".gitignore")
    git(root, "commit", "-q", "-m", "ignore")
    (root / "skip.log").write_text("x\n", encoding="utf-8")
    (root / "keep.txt").write_text("x\n", encoding="utf-8")
    assert changed_files(root) == ["keep.txt"]


def test_branch_commit_needs_base(tmp_path: Path) -> None:
    root = init(tmp_path)
    git(root, "checkout", "-q", "-b", "feature")
    (root / "feat.py").write_text("z = 3\n", encoding="utf-8")
    git(root, "add", "feat.py")
    git(root, "commit", "-q", "-m", "feat")
    assert changed_files(root) == []
    assert changed_files(root, base="main") == ["feat.py"]


def test_unusual_names_come_back_exactly(tmp_path: Path) -> None:
    root = init(tmp_path)
    (root / "a b.py").write_text("x = 1\n", encoding="utf-8")
    (root / "café.py").write_text("x = 1\n", encoding="utf-8")
    assert changed_files(root) == ["a b.py", "café.py"]


def test_subfolder_root_returns_only_its_files(tmp_path: Path) -> None:
    root = init(tmp_path)
    (root / "pkg").mkdir()
    (root / "pkg" / "inner.py").write_text("x = 1\n", encoding="utf-8")
    (root / "outer.py").write_text("x = 1\n", encoding="utf-8")
    (root / "base.txt").write_text("edited\n", encoding="utf-8")
    git(root, "add", "pkg/inner.py")
    (root / "pkg" / "other.py").write_text("x = 1\n", encoding="utf-8")
    assert changed_files(root / "pkg") == ["inner.py", "other.py"]


def test_fresh_repository_without_commit(tmp_path: Path) -> None:
    root = init(tmp_path, commit=False)
    (root / "staged.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "add", "staged.py")
    (root / "loose.py").write_text("x = 1\n", encoding="utf-8")
    assert changed_files(root) == ["loose.py", "staged.py"]


def test_non_git_folder_raises(tmp_path: Path) -> None:
    folder = tmp_path / "plain"
    folder.mkdir()
    # an isolated folder inside tmp_path is not inside any work tree
    with pytest.raises(ChangedFilesError, match="git work tree"):
        changed_files(folder)


@pytest.mark.parametrize("base", ["-x", "--output=/tmp/x"])
def test_option_like_base_runs_no_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base: str) -> None:
    calls: list[list[str]] = []

    def record(*args: object, **kwargs: object) -> None:
        calls.append(list(args))  # type: ignore[arg-type]

    monkeypatch.setattr(changes, "run_command", record)
    with pytest.raises(ChangedFilesError, match="not an option"):
        changed_files(tmp_path, base=base)
    assert calls == []


def test_unknown_base_raises(tmp_path: Path) -> None:
    root = init(tmp_path)
    with pytest.raises(ChangedFilesError, match="'nope' is not a valid git commit"):
        changed_files(root, base="nope")
