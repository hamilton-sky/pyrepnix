from pyrepnix.audit import explain, render_insights, scope_report
from pyrepnix.config.settings import Config
from pyrepnix.repository.detect import detect_repository


def test_member_inventory_uses_local_configuration_and_modes(repo):
    repo.write("packages/one/pyproject.toml", '[project]\nname="one"\n[dependency-groups]\ndev=["ruff"]\n')
    repo.write("packages/one/src/one.py", "VALUE = 1\n")
    repo.write("packages/two/pyproject.toml", '[project]\nname="two"\n')
    repo.write("packages/two/src/two.py", "VALUE = 2\n")
    ctx = detect_repository(repo.root)
    cfg = Config(scope_modes={"packages/two": {"types": "required", "lint": "off"}})
    report = scope_report(ctx, cfg)
    assert report["evidenceKind"] == "configuration-inventory"
    assert not report["executed"] and not report["verified"]
    members = {scope["path"]: {c["category"]: c for c in scope["categories"]} for scope in report["scopes"]}
    assert members["packages/one"]["lint"]["coverage"] == "covered"
    assert members["packages/two"]["lint"]["coverage"] == "off"
    assert members["packages/two"]["types"]["coverage"] == "missing"
    assert report["recommendations"][0]["scope"] == "packages/two"
    assert report["recommendations"][0]["category"] == "types"
    assert not any(r["scope"] == "packages/two" and "lint" in r["categories"] for r in report["recommendations"])


def test_explain_uses_capabilities_and_excludes_disabled_tools(repo):
    ctx = detect_repository(repo.root)
    report = explain(ctx, Config(disabled_providers=["ruff-format", "black"]), "format")
    category = report["scopes"][0]["categories"][0]
    capabilities = {cap["id"]: cap for cap in category["capabilities"]}
    assert capabilities["code-format"]["coverage"] == "disabled"
    assert capabilities["import-order"]["coverage"] == "missing"
    assert [rec["provider"] for rec in report["recommendations"]] == ["isort"]
    assert "No checks executed or verified" in render_insights(report)
