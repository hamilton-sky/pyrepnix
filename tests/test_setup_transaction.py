from __future__ import annotations

from pathlib import Path

import pytest

from pyrepnix.repository.transaction import SetupTransaction, TransactionError


@pytest.mark.parametrize("old", [None, b"before"])
def test_restore_dependency_changes(tmp_path: Path, old: bytes | None) -> None:
    lock = tmp_path / "uv.lock"
    if old is not None:
        lock.write_bytes(old)
        lock.chmod(0o640)
    transaction = SetupTransaction(tmp_path, ("uv.lock",))
    lock.write_bytes(b"after")
    transaction.expected = transaction.observe()
    assert transaction.rollback() == ["Rolled back uv.lock."]
    if old is None:
        assert not lock.exists()
    else:
        assert lock.read_bytes() == old
        assert lock.stat().st_mode & 0o777 == 0o640


def test_managed_creation_and_parent_cleanup(tmp_path: Path) -> None:
    name = ".github/workflows/quality.yml"
    transaction = SetupTransaction(tmp_path, (name,))
    transaction.write(name, None, b"workflow")
    assert (tmp_path / name).read_bytes() == b"workflow"
    assert transaction.rollback() == [f"Rolled back {name}."]
    assert not (tmp_path / ".github").exists()


def test_intervening_mutation_preserved(tmp_path: Path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_bytes(b"before")
    transaction = SetupTransaction(tmp_path, ("pyproject.toml",))
    transaction.write("pyproject.toml", b"before", b"after")
    path.write_bytes(b"intervening edit")
    assert "Could not safely roll back" in transaction.rollback()[0]
    assert path.read_bytes() == b"intervening edit"


@pytest.mark.parametrize("name", ["../external", ".github/workflows/quality.yml", "uv.lock"])
def test_unsafe_paths_refused(tmp_path: Path, name: str) -> None:
    (tmp_path / ".github").symlink_to(tmp_path.parent, target_is_directory=True)
    (tmp_path / "uv.lock").symlink_to(tmp_path.parent / "absent")
    with pytest.raises(TransactionError):
        SetupTransaction(tmp_path, (name,))


@pytest.mark.parametrize("backup_fails", [False, True])
def test_failed_installer_recovers_only_manager_lock_and_preserves_backup(
    repo, monkeypatch, capsys, backup_fails
) -> None:
    from pyrepnix.config.settings import load_config
    from pyrepnix.repository.detect import detect_repository
    from pyrepnix.runners.command import CommandResult
    from pyrepnix.setup import apply_plan, build_plan

    lock = repo.write("uv.lock", "version = 1\n")
    repo.tool("uv")
    project = repo.root / "pyproject.toml"
    before = project.read_bytes()
    ctx = detect_repository(repo.root)
    config = load_config(repo.root, ctx.pyproject)
    plan = build_plan(ctx, config, ["mypy"])

    def fail(args, cwd, timeout):
        lock.write_text("version = 2\n")
        (cwd / "poetry.lock").write_text("new lock\n")
        return CommandResult(args, "", "", 3, 1)

    if backup_fails:

        def fail_backup(*args):
            raise OSError("backup failed")

        monkeypatch.setattr(SetupTransaction, "backup", fail_backup)
    monkeypatch.setattr("pyrepnix.setup.run_command", fail)
    assert apply_plan(ctx, config, plan, yes=True, render=lambda _: "") == 2
    assert project.read_bytes() == before
    assert lock.read_text() == ("version = 2\n" if backup_fails else "version = 1\n")
    assert (repo.root / "poetry.lock").read_text() == "new lock\n"
    import re

    diagnostic = capsys.readouterr().err
    if backup_fails:
        assert "backup failed" in diagnostic
        return
    match = re.search(r"Saved post-installer uv.lock to (.+?)\. ", diagnostic)
    assert match is not None
    backup = Path(match.group(1))
    assert backup.read_text() == "version = 2\n"
    assert backup.parent.stat().st_mode & 0o777 == 0o700
    assert repo.root not in backup.parents
