from pyrepnix.config.settings import Config
from pyrepnix.planning import plan_tasks
from pyrepnix.repository.detect import detect_repository
from pyrepnix.repository.impact import scope_impact


def workspace(root):
    (root / "pyproject.toml").write_text('[project]\nname = "root"\ndependencies = ["pytest"]\n')
    (root / "test_all.py").touch()
    for path, name, extra in [
        ("core", "http_core", 'dependencies = ["app"]'),
        ("client", "client", '[project.optional-dependencies]\nweb = ["HTTP.Core[fast]>=1"]'),
        ("app", "app", '[dependency-groups]\ntest = ["client"]'),
        ("other", "other", 'dependencies = ["root"]'),
    ]:
        member = root / path
        member.mkdir()
        (member / "pyproject.toml").write_text(f'[project]\nname = "{name}"\n{extra}\n')
        (member / "test_local.py").touch()
    return detect_repository(root)


def test_changed_plan_follows_workspace_consumers_even_through_cycles(tmp_path):
    ctx = workspace(tmp_path)
    tasks, missing = plan_tasks(ctx, Config(), only="tests", changed=["core/deleted.py"], preview=True)
    assert not missing
    selected = {task.scope: task.reason for task in tasks if task.id.startswith("pytest@")}
    assert set(selected) == {".", "core", "client", "app"}
    assert "client" in selected["app"] and "core" in selected["app"]
    assert "core" in selected["client"]
    assert set(scope_impact(ctx, [])) == {"."}
    assert set(scope_impact(ctx, ["test_all.py"])) == {".", "other"}


def test_unknown_member_metadata_selects_all_suites(tmp_path):
    ctx = workspace(tmp_path)
    for metadata in ("[invalid", '[project]\ndynamic = ["dependencies"]'):
        (tmp_path / "client/pyproject.toml").write_text(metadata)
        assert set(scope_impact(ctx, ["core/code.py"])) == {s.path for s in ctx.scopes}


def test_member_requirements_and_dynamic_root(tmp_path):
    workspace(tmp_path)
    (tmp_path / "other/requirements.txt").write_text("http-core>=1\n")
    ctx = detect_repository(tmp_path)
    assert "other" in scope_impact(ctx, ["core/code.py"])
    ctx.pyproject["project"]["dynamic"] = ["optional-dependencies"]
    assert set(scope_impact(ctx, ["other/code.py"])) == {s.path for s in ctx.scopes}
