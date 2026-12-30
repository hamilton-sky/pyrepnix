from __future__ import annotations

import json
from dataclasses import replace
from importlib.metadata import EntryPoint, EntryPoints
from pathlib import Path
from unittest.mock import Mock

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import Config, ConfigError, CustomCheck
from pyrepnix.core.models import Finding
from pyrepnix.plugins import PLUGIN_GROUP, load_plugins, providers_for
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.catalog import PROVIDERS
from pyrepnix.repository.toml import load_toml
from pyrepnix.sdk import PLUGIN_API_VERSION, CommandResult
from pyrepnix.sdk import Finding as SDKFinding
from pyrepnix.sdk import Outcome as SDKOutcome
from pyrepnix.sdk import Provider as SDKProvider
from pyrepnix.sdk import RunInput as SDKRunInput


def _run(inp: RunInput) -> Outcome:
    return Outcome(
        findings=[Finding("plugin-demo", "documentation", "demo-check", "warning", "A finding from a plugin.")]
    )


DEMO = Provider(
    id="plugin-demo",
    name="Plugin demo",
    category="documentation",
    packages=(),
    binary=None,
    description="A provider for tests.",
    docs="",
    run=_run,
    zero_config=True,
)


def _entries(monkeypatch, *entries):
    discovery = Mock(return_value=entries)
    monkeypatch.setattr("pyrepnix.plugins.metadata.entry_points", discovery)
    return discovery


def _entry(name, target=None, error=None):
    entry = Mock()
    entry.name = name
    entry.load = Mock(return_value=target, side_effect=error)
    return entry


def _cli(repo, capsys, *args):
    code = main(["-C", str(repo.root), "--no-color", *args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_plugins_are_explicit(repo, monkeypatch, capsys) -> None:
    entry = _entry("demo", DEMO)
    discovery = _entries(monkeypatch, entry)
    assert load_plugins([], Config()) == ()
    assert providers_for(Config()) == PROVIDERS
    assert _cli(repo, capsys, "categories")[0] == 0
    assert _cli(repo, capsys, "check", "documentation")[0] == 0
    assert _cli(repo, capsys, "audit")[0] == 0
    repo.write("pyrepnix.toml", 'plugins = ["demo"]\n')
    code, _, err = _cli(repo, capsys, "audit")
    assert code == 2 and "Unknown key 'plugins'" in err
    discovery.assert_not_called()
    entry.load.assert_not_called()


def test_selected_plugins_load_once_in_requested_order(monkeypatch) -> None:
    demo = _entry("demo", DEMO)
    second_provider = replace(DEMO, id="plugin-other")
    factory = Mock(return_value=second_provider)
    other = _entry("other", factory)
    ignored = _entry("ignored", error=AssertionError("unexpected load"))
    discovery = _entries(monkeypatch, demo, other, ignored)
    config = Config()
    config.plugins = load_plugins(["other", "demo", "other"], config)
    assert providers_for(config) == (*PROVIDERS, second_provider, DEMO)
    discovery.assert_called_once_with(group=PLUGIN_GROUP)
    factory.assert_called_once_with()
    demo.load.assert_called_once_with()
    other.load.assert_called_once_with()
    ignored.load.assert_not_called()


def test_plugin_check_plan_audit_categories_and_findings(repo, monkeypatch, capsys) -> None:
    runner = Mock(side_effect=_run)
    provider = replace(DEMO, run=runner)
    _entries(monkeypatch, _entry("demo", provider))
    code, out, _ = _cli(repo, capsys, "categories", "--plugin", "demo")
    assert code == 0 and "plugin-demo" in out
    code, out, _ = _cli(repo, capsys, "audit", "--plugin", "demo", "--format", "json")
    assert code == 0
    categories = {row["category"]: row for row in json.loads(out)["categories"]}
    assert categories["documentation"]["coverage"] == "covered"
    [status] = categories["documentation"]["providers"]
    assert status["id"] == provider.id and status["state"] == "active"
    assert "loaded from an explicitly selected plugin" in status["evidence"]
    code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--plan", "--format", "json")
    assert code == 0
    [task] = json.loads(out)["tasks"]
    assert task["provider"] == provider.id and task["available"]
    runner.assert_not_called()
    code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--format", "json")
    assert code == 1
    [result] = json.loads(out)["results"]
    assert result["provider"] == provider.id and result["category"] == "documentation"
    assert result["status"] == "fail"
    assert result["findings"][0]["message"] == "A finding from a plugin."
    runner.assert_called_once()


def test_plugin_disabled_or_category_off(repo, monkeypatch, capsys) -> None:
    runner = Mock(side_effect=_run)
    _entries(monkeypatch, _entry("demo", replace(DEMO, run=runner)))
    repo.write("pyrepnix.toml", '[providers]\ndisable = ["plugin-demo"]\n')
    code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--format", "json")
    assert code == 0 and json.loads(out)["results"] == []
    repo.write("pyrepnix.toml", '[categories]\ndocumentation = "off"\n')
    code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--format", "json")
    assert code == 0 and json.loads(out)["results"] == []
    runner.assert_not_called()


def test_policy_cannot_enable_disabled_plugin_category(repo, monkeypatch, capsys) -> None:
    runner = Mock(side_effect=_run)
    _entries(monkeypatch, _entry("demo", replace(DEMO, run=runner)))
    repo.write("pyrepnix.toml", '[categories]\ndocumentation = "off"\n')
    policy = repo.write(
        "policy.toml", '[policy]\nname = "Team"\nversion = "1"\nrequired-categories = ["documentation"]\n'
    )
    code, _, err = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--policy", str(policy))
    assert code == 2
    assert "documentation requires explicit repository authorization to enable execution" in err
    runner.assert_not_called()


def test_plugin_load_failures_and_ambiguity(repo, monkeypatch, capsys) -> None:
    entry = _entry("demo", DEMO)
    _entries(monkeypatch, entry)
    with pytest.raises(ConfigError, match="not installed"):
        load_plugins(["demo", "missing"], Config())
    entry.load.assert_not_called()
    _entries(monkeypatch, entry, _entry("demo", DEMO))
    with pytest.raises(ConfigError, match="multiple installed entry points"):
        load_plugins(["demo"], Config())
    entry.load.assert_not_called()
    _entries(monkeypatch, _entry("demo", error=ImportError("broken package")))
    code, _, err = _cli(repo, capsys, "audit", "--plugin", "demo")
    assert code == 2 and "demo" in err and "broken package" in err
    _entries(monkeypatch, _entry("demo", error=SystemExit(0)))
    assert _cli(repo, capsys, "check", "--plugin", "demo")[0] == 2


@pytest.mark.parametrize(
    ("target", "message"),
    [
        (object(), "expected a Provider"),
        (replace(DEMO, id="ruff"), "duplicate or reserved provider id"),
        (replace(DEMO, id="isolated-imports"), "duplicate or reserved provider id"),
        (replace(DEMO, id="invalid/id"), "invalid id"),
        (replace(DEMO, category="unknown-category"), "invalid category"),
        (replace(DEMO, extra_categories=("documentation",)), "duplicate categories"),
        (replace(DEMO, extra_categories=("unknown-category",)), "invalid category"),
        (replace(DEMO, packages="ruff"), "invalid packages"),
        (replace(DEMO, run=None), "invalid run"),
        (replace(DEMO, run="not-callable"), "invalid run"),
        (replace(DEMO, zero_config="yes"), "invalid zero_config"),
        (replace(DEMO, usage="("), "invalid usage"),
        (replace(DEMO, depends_on="ruff"), "invalid depends_on"),
    ],
)
def test_plugin_invalid_descriptor(monkeypatch, target, message) -> None:
    _entries(monkeypatch, _entry("demo", target))
    with pytest.raises(ConfigError, match=message):
        load_plugins(["demo"], Config())


def test_plugin_id_collisions(monkeypatch) -> None:
    _entries(monkeypatch, _entry("demo", DEMO), _entry("other", DEMO))
    with pytest.raises(ConfigError, match="duplicate or reserved provider id 'plugin-demo'"):
        load_plugins(["demo", "other"], Config())
    custom = CustomCheck("plugin-demo", "Custom", "lint", ["echo", "hi"])
    with pytest.raises(ConfigError, match="duplicate or reserved provider id 'plugin-demo'"):
        load_plugins(["demo"], Config(custom_checks=[custom]))


def test_plugin_bad_detection_callback_fails_closed(repo, monkeypatch, capsys) -> None:
    def broken(ctx):
        raise ValueError("bad detection")

    _entries(monkeypatch, _entry("demo", replace(DEMO, applies=broken)))
    code, _, err = _cli(repo, capsys, "audit", "--plugin", "demo")
    assert code == 2 and "failed in applies" in err and "bad detection" in err
    _entries(monkeypatch, _entry("demo", replace(DEMO, applies=lambda ctx: "yes")))
    code, _, err = _cli(repo, capsys, "check", "--plugin", "demo", "--plan")
    assert code == 2 and "must return a boolean" in err


def test_plugin_bad_runner_fails_closed(repo, monkeypatch, capsys) -> None:
    for runner in (Mock(return_value=None), Mock(side_effect=SystemExit(0))):
        _entries(monkeypatch, _entry("demo", replace(DEMO, run=runner)))
        code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--format", "json")
        assert code == 2
        [result] = json.loads(out)["results"]
        assert result["status"] == "error"
        assert "failed unexpectedly" in result["message"]


def test_example_package_entry_point(repo, monkeypatch, capsys) -> None:
    example = Path(__file__).resolve().parents[1] / "examples" / "provider-plugin"
    monkeypatch.syspath_prepend(str(example / "src"))
    declared = load_toml(example / "pyproject.toml")["project"]["entry-points"][PLUGIN_GROUP]
    entries = EntryPoints(EntryPoint(name, target, PLUGIN_GROUP) for name, target in declared.items())
    monkeypatch.setattr("pyrepnix.plugins.metadata.entry_points", lambda group: entries.select(group=group))
    code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "example-readme", "--format", "json")
    assert code == 1
    [result] = json.loads(out)["results"]
    assert result["findings"][0]["type"] == "missing-readme"
    repo.write("README.md", "# Welcome\n")
    assert _cli(repo, capsys, "check", "documentation", "--plugin", "example-readme")[0] == 0


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "other"},
        {"category": "ci"},
        {"metadata": {"bad": object()}},
        {"line": "one"},
    ],
)
def test_malformed_plugin_finding_cannot_pass(repo, monkeypatch, capsys, change):
    finding = replace(_run(None).findings[0], **change)
    _entries(monkeypatch, _entry("demo", replace(DEMO, run=lambda inp: Outcome(findings=[finding]))))
    code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--format", "json")
    assert code == 2
    assert json.loads(out)["results"][0]["status"] == "error"


def test_omitting_plugin_does_not_resolve_its_baseline(repo, monkeypatch, capsys):
    _entries(monkeypatch, _entry("demo", DEMO))
    repo.tool("pytest")
    repo.tool("ruff", stdout="[]")
    assert _cli(repo, capsys, "check", "--plugin", "demo", "--write-baseline")[0] == 0
    baseline = repo.root / ".pyrepnix-baseline.json"
    before = baseline.read_bytes()
    assert json.loads(before)["entries"][0]["plugin"] is True
    code, out, _ = _cli(repo, capsys, "check", "--format", "json")
    assert code == 2 and json.loads(out)["summary"]["resolvedFindings"] is None
    assert _cli(repo, capsys, "check", "--prune-baseline")[0] == 2
    assert before == baseline.read_bytes()
    _entries(monkeypatch, _entry("demo", replace(DEMO, run=lambda inp: Outcome())))
    assert _cli(repo, capsys, "check", "--plugin", "demo", "--prune-baseline")[0] == 0
    assert json.loads(baseline.read_bytes())["entries"] == []


def test_plugin_package_names_are_normalized(repo, capsys, monkeypatch):
    repo.write("requirements.txt", "some-pkg\n")
    plugin = replace(DEMO, packages=("Some_Pkg",))
    _entries(monkeypatch, _entry("demo", plugin))
    code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--format", "json")
    assert code == 1
    assert json.loads(out)["summary"]["findings"] == 1


def test_plugin_cannot_report_a_spawn_failure_as_success(repo, capsys, monkeypatch):
    command = CommandResult(["oops"], "", "", None, 0, spawn_error="missing")
    _entries(monkeypatch, _entry("demo", replace(DEMO, run=lambda inp: Outcome(commands=[command]))))
    code, out, _ = _cli(repo, capsys, "check", "documentation", "--plugin", "demo", "--format", "json")
    assert code == 2
    assert "did not complete" in json.loads(out)["results"][0]["message"]


def test_sdk_exports_share_runtime_types() -> None:
    assert SDKProvider is Provider
    assert SDKRunInput is RunInput
    assert SDKOutcome is Outcome
    assert SDKFinding is Finding
    assert PLUGIN_API_VERSION == 1


@pytest.mark.parametrize("factory", [False, True])
def test_explicit_api_version_is_supported(monkeypatch, factory) -> None:
    provider = replace(DEMO, api_version=PLUGIN_API_VERSION)
    target = (lambda: provider) if factory else provider
    _entries(monkeypatch, _entry("demo", target))
    assert load_plugins(["demo"], Config()) == (provider,)


@pytest.mark.parametrize("version", [0, 2, -1, True, "1", 1.0])
def test_incompatible_api_version_is_rejected(repo, capsys, monkeypatch, version) -> None:
    provider = replace(DEMO, api_version=version)
    _entries(monkeypatch, _entry("demo", lambda: provider))
    code, _, err = _cli(repo, capsys, "check", "documentation", "--plugin", "demo")
    assert code == 2
    assert "demo" in err and "api_version" in err
    with pytest.raises(ConfigError, match="api_version"):
        providers_for(Config(plugins=(provider,)))
