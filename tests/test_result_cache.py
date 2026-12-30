from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pyrepnix.check import run_check
from pyrepnix.config.baseline import BaselineError, write_baseline
from pyrepnix.config.settings import Config, CustomCheck
from pyrepnix.repository.detect import detect_repository


@pytest.fixture
def native_repo(tmp_path, monkeypatch):
    ruff = Path(sys.executable).parent / "ruff"
    if not ruff.is_file():
        pytest.skip("requires native Ruff from the development environment")
    root = tmp_path / "repo"
    binary = root / ".venv" / "bin" / "ruff"
    binary.parent.mkdir(parents=True)
    shutil.copy2(ruff, binary)
    (root / "pyproject.toml").write_text("[dependency-groups]\ndev = ['ruff']\n", encoding="utf-8")
    (root / "sample.py").write_text("import os\n", encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("PATH", "/nonexistent")
    return root, tmp_path / "cache" / "pyrepnix" / "checks-v1"


def _run(root: Path, cache=True, config=None):
    return run_check(detect_repository(root), config or Config(), "lint", cache=cache, provenance=False)


def test_cache_hit_in_other_process_reclassifies_findings_and_invalidates_source(native_repo):
    root, store = native_repo
    args = [sys.executable, "-m", "pyrepnix", "check", "lint", "-C", str(root), "--cache", "--format", "json"]

    def call():
        process = subprocess.run(args, cwd=root, capture_output=True, text=True, env=os.environ.copy(), check=False)
        assert process.returncode in (0, 1), process.stderr
        return json.loads(process.stdout)["results"][0]

    first = call()
    second = call()
    assert first["status"] == "fail" and first["executed"] and not first.get("cacheHit")
    assert second["status"] == "fail" and second["cacheHit"] and not second["executed"]
    assert first["findings"] == second["findings"]
    assert len(list(store.glob("*.json"))) == 1
    (root / "sample.py").write_text("VALUE = 1\n", encoding="utf-8")
    fresh = call()
    assert fresh["status"] == "pass" and not fresh.get("cacheHit")
    assert call()["cacheHit"]


def test_cache_disabled_by_default_failure_to_read_falls_back_and_baseline_refuses(native_repo):
    root, store = native_repo
    first = _run(root)
    assert first.results[0].executed and first.exit_code == 1
    cached = _run(root)
    assert cached.cache_hits == 1
    assert _run(root, cache=False).cache_hits == 0
    with pytest.raises(BaselineError, match="cached results"):
        write_baseline(root, ".baseline.json", cached.results)
    (entry,) = store.glob("*.json")
    entry.write_text("{malformed", encoding="utf-8")
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 1


def test_configuration_environment_and_new_or_deleted_files_invalidate_snapshot(native_repo, monkeypatch):
    root, _ = native_repo
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 1
    monkeypatch.setenv("SPECIAL_TEST_ENV", "changed")
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 1
    extra = root / "extra.py"
    extra.write_text("import sys\n", encoding="utf-8")
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 1
    extra.unlink()
    assert _run(root).cache_hits == 0
    (root / "ruff.toml").write_text("line-length = 100\n", encoding="utf-8")
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 1
    assert _run(root, config=Config(severity_threshold="error")).cache_hits == 0


def test_custom_checks_and_wrappers_are_never_reused(native_repo):
    root, store = native_repo
    config = Config(custom_checks=[CustomCheck("custom", "Custom", "lint", [sys.executable, "-c", "pass"])])
    _run(root, config=config)
    results = {result.provider: result for result in _run(root, config=config).results}
    assert results["custom"].executed and not results["custom"].cache_hit
    assert results["ruff"].cache_hit
    assert len(list(store.glob("*.json"))) == 1
    binary = root / ".venv" / "bin" / "ruff"
    binary.write_text(f"#!{sys.executable}\nprint('[]')\n", encoding="utf-8")
    assert _run(root, config=config).cache_hits == 0
    assert _run(root, config=config).cache_hits == 0


def test_cache_rejects_extended_configuration_and_local_symlinks(native_repo):
    root, _ = native_repo
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 1
    (root / "copy.py").symlink_to(root / "sample.py")
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 0
    (root / "copy.py").unlink()
    extended = root.parent / "rules.toml"
    extended.write_text("line-length = 100\n", encoding="utf-8")
    (root / "ruff.toml").write_text("extend = '../rules.toml'\n", encoding="utf-8")
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 0


def test_cache_miss_ignores_stale_native_ruff_cache_when_file_mtime_is_preserved(native_repo):
    root, _ = native_repo
    source = root / "sample.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    plain = _run(root, cache=False)
    assert plain.exit_code == 0
    assert _run(root).exit_code == 0
    info = source.stat()
    source.write_text("import os\n", encoding="utf-8")
    os.utime(source, ns=(info.st_atime_ns, info.st_mtime_ns))
    fresh = _run(root)
    assert fresh.exit_code == 1 and fresh.cache_hits == 0
    assert "--no-cache" in fresh.results[0].command
    assert _run(root).exit_code == 1


def test_native_cache_bypasses_environment_expanded_src_paths(native_repo, monkeypatch):
    root, _ = native_repo
    external = root.parent / "external"
    external.mkdir()
    monkeypatch.setenv("EXTERNAL_SRC", str(external))
    (root / "ruff.toml").write_text('src = ["$EXTERNAL_SRC"]\n', encoding="utf-8")
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 0


def test_plugin_callbacks_do_not_invalidate_ruff_cache(native_repo):
    from pyrepnix.providers.base import Outcome, Provider

    root, _ = native_repo
    calls = []

    def runner(inp):
        calls.append(inp)
        return Outcome()

    provider = Provider("local", "Local plugin", "lint", (), None, "A local check", "", runner, zero_config=True)
    config = Config(plugins=(provider,))
    _run(root, config=config)
    results = {result.provider: result for result in _run(root, config=config).results}
    assert len(calls) == 2
    assert results["local"].executed and not results["local"].cache_hit
    assert results["ruff"].cache_hit


def test_cache_declines_custom_git_ignore_configuration(native_repo):
    root, _ = native_repo
    global_ignore = root.parent / "global-ignore"
    global_ignore.write_text("sample.py\n", encoding="utf-8")
    (Path.home() / ".gitconfig").write_text(f"[core]\nexcludesFile = {global_ignore}\n", encoding="utf-8")
    git = root / ".git"
    git.mkdir()
    (git / "config").write_text("[core]\nexcludesFile = /nonexistent\n", encoding="utf-8")
    assert _run(root).cache_hits == 0
    assert _run(root).cache_hits == 0
    global_ignore.write_text("", encoding="utf-8")
    assert _run(root).cache_hits == 0


@pytest.fixture
def regression_repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("def public(x): pass\n")
    return root


def _regression_run(root, category, config):
    return run_check(detect_repository(root), config, category, cache=True, provenance=False)


def test_static_api_cache_tracks_sources_snapshot_and_package_names(regression_repo):
    from pyrepnix.providers.regressions import write_api_snapshot

    root = regression_repo
    config = Config(api_paths=["pkg"])
    write_api_snapshot(root, config, overwrite=False)

    def run():
        return _regression_run(root, "api-compatibility", config)

    first = run()
    assert first.exit_code == 0 and first.results[0].executed
    second = run()
    assert second.cache_hits == 1 and not second.results[0].executed
    assert second.results[0].message == first.results[0].message
    (root / "README.md").write_text("Unrelated change")
    assert run().cache_hits == 1
    source = root / "pkg" / "__init__.py"
    source.write_text("def public(): pass\n")
    assert run().exit_code == 1
    failed = run()
    assert failed.exit_code == 1 and failed.cache_hits == 1
    write_api_snapshot(root, config, overwrite=True)
    assert run().cache_hits == 0
    assert run().exit_code == 0
    (root / "pkg" / "extra.py").write_text("def another(): pass\n")
    assert run().cache_hits == 0
    assert run().cache_hits == 1
    source.unlink()
    assert run().cache_hits == 0


def test_compare_only_cache_tracks_inputs_and_threshold(regression_repo):
    root = regression_repo
    config = Config(performance_baseline="before.json", performance_report="after.json")

    def measurement(filename, mean):
        (root / filename).write_text(json.dumps({"benchmarks": [{"name": "case", "stats": {"mean": mean}}]}))

    def run():
        return _regression_run(root, "performance", config)

    measurement("before.json", 1.0)
    measurement("after.json", 1.5)
    first = run()
    assert first.exit_code == 1 and first.cache_hits == 0
    hit = run()
    assert hit.cache_hits == 1 and hit.results[0].findings == first.results[0].findings
    (root / "pkg" / "__init__.py").write_text("changed = True\n")
    assert run().cache_hits == 1
    config.performance_max_regression_percent = 100.0
    assert run().cache_hits == 0
    assert run().exit_code == 0 and run().cache_hits == 1
    measurement("before.json", 0.1)
    assert run().cache_hits == 0
    assert run().exit_code == 1
    measurement("after.json", 0.1)
    assert run().cache_hits == 0
    assert run().exit_code == 0
    (root / "after.json").write_text("{}")
    assert run().exit_code == 2 and run().cache_hits == 0


def test_static_comparison_cache_bypasses_symlinks(regression_repo):
    root = regression_repo
    config = Config(performance_baseline="before.json", performance_report="after.json")
    data = json.dumps({"benchmarks": [{"name": "case", "stats": {"mean": 1.0}}]})
    (root / "before.json").write_text(data)
    (root / "data.json").write_text(data)
    (root / "after.json").symlink_to(root / "data.json")
    for _ in range(2):
        result = _regression_run(root, "performance", config)
        assert result.exit_code == 0 and result.cache_hits == 0


def test_execution_mode_bypasses_result_cache(regression_repo):
    from pyrepnix.planning import Task
    from pyrepnix.providers.catalog import PROVIDERS_BY_ID
    from pyrepnix.result_cache import eligible

    task = Task("performance", "Benchmark", ("performance",), PROVIDERS_BY_ID["performance"], [])
    assert eligible(task, Config())
    assert not eligible(task, Config(performance_run=True))
