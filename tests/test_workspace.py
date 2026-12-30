from pyrepnix.config.settings import Config
from pyrepnix.providers.base import RunInput
from pyrepnix.providers.monorepo import MONOREPO
from pyrepnix.repository.detect import detect_repository
from pyrepnix.repository.workspace import applicability, graph, members, render_graph


def test_member_roles_and_edges(repo):
    repo.write("packages/core/pyproject.toml", '[project]\nname = "HTTP_Core"\n[build-system]\n')
    repo.write(
        "packages/server/pyproject.toml",
        '[project]\nname = "server"\ndependencies = ["http-core>=1", "fastapi"]\n',
    )
    repo.write("packages/server/tests/test_server.py", "")
    ctx = detect_repository(repo.root)
    data = graph(ctx)
    assert data["edges"] == [{"source": "packages/server", "target": "packages/core", "dependency": "http-core"}]
    assert data["nodes"][1]["roles"] == ["library"]
    assert data["nodes"][2]["roles"] == ["web-app"]
    assert data["nodes"][2]["hasTests"]
    assert "packages/server -> packages/core" in render_graph(data)
    assert members(ctx) is members(ctx)
    assert "packages/server/tests/test_server.py" not in members(ctx)["."].files
    assert applicability(MONOREPO, ctx, Config()) == {".": False, "packages/core": False, "packages/server": False}


def test_monorepo_checks(repo, tmp_path):
    repo.write("a/pyproject.toml", '[project]\nname="a"\ndependencies=["foo==1"]\nrequires-python="<3.11"\n')
    repo.write("b/pyproject.toml", '[project]\nname="b"\ndependencies=["foo>=2"]\nrequires-python=">=3.11"\n')
    ctx = detect_repository(repo.root)
    config = Config(workspace_enabled=True)
    assert MONOREPO.run
    outcome = MONOREPO.run(RunInput(ctx, config, [], 1, tmp_path))
    assert {finding.type for finding in outcome.findings} == {"dependency-conflict", "python-version-conflict"}
    assert all(finding.file == "b/pyproject.toml" for finding in outcome.findings)
    config.check_dependency_consistency = False
    config.check_python_versions = False
    assert not MONOREPO.run(RunInput(ctx, config, [], 1, tmp_path)).findings
