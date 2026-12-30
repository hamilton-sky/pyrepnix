from __future__ import annotations

import json

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import parse_config
from pyrepnix.providers.regressions import RegressionError, write_api_snapshot


def _cli(repo, capsys, *args):
    code = main(["-C", str(repo.root), "--no-color", *args])
    output = capsys.readouterr()
    return code, output.out, output.err


def _api_config(repo):
    repo.write("pyrepnix.toml", '[api-compatibility]\npaths = ["src/demo"]\n')


def _benchmark_config(repo, *, threshold=10):
    repo.write(
        "pyrepnix.toml",
        f'[performance]\nbaseline = "before.json"\nreport = "after.json"\nmax-regression-percent = {threshold}\n',
    )


def _benchmarks(repo, file, *pairs):
    repo.write(file, json.dumps({"benchmarks": [{"fullname": name, "stats": {"mean": mean}} for name, mean in pairs]}))


def _check(repo, capsys, category):
    code, out, _ = _cli(repo, capsys, "check", category, "--format", "json")
    (result,) = json.loads(out)["results"]
    return code, result


def test_regressions_are_opt_in_and_require_configuration(repo, capsys):
    code, out, _ = _cli(repo, capsys, "audit", "--format", "json")
    assert code == 0
    categories = {c["category"]: c for c in json.loads(out)["categories"]}
    for category in ("api-compatibility", "performance"):
        assert categories[category]["coverage"] == "missing"
        assert categories[category]["recommendation"]["provider"] == category
    code, out, _ = _cli(repo, capsys, "check", "performance", "--format", "json")
    assert json.loads(out)["results"] == [] and code == 2
    assert json.loads(out)["summary"]["missingRequired"] == ["performance"]
    repo.write("pyrepnix.toml", '[categories]\napi-compatibility = "required"\nperformance = "required"\n')
    code, out, _ = _cli(repo, capsys, "check", "performance", "--format", "json")
    assert code == 2
    assert json.loads(out)["summary"]["missingRequired"] == ["performance"]


def test_snapshot_and_api_check_are_static_and_deterministic(repo, capsys):
    _api_config(repo)
    repo.write("src/demo/__init__.py", 'from ._implementation import Client\n__all__ = ["Client"]\n')
    source = repo.write(
        "src/demo/_implementation.py",
        """
        raise RuntimeError("should never execute")
        class Client:
            def __init__(self, address: str, retries: int = 3): ...
            def send(self, data, /, *, timeout=1): ...
            def close(self): ...
            def _internal(self): ...
        """,
    )
    assert _cli(repo, capsys, "snapshot", "api")[0] == 0
    snapshot = repo.root / ".pyrepnix-api.json"
    original = snapshot.read_bytes()
    symbols = json.loads(original)["symbols"]
    assert "demo.Client" in symbols and "demo.Client.send" in symbols
    assert "demo.Client._internal" not in symbols and "demo._implementation" not in symbols
    assert _cli(repo, capsys, "snapshot", "api")[0] == 2
    assert _cli(repo, capsys, "snapshot", "api", "--overwrite")[0] == 0
    assert snapshot.read_bytes() == original
    assert _check(repo, capsys, "api-compatibility")[0] == 0
    source.write_text(
        "class Client:\n    def __init__(self, address: str, retries: int = 4): ...\n"
        "    def send(self, data, /, *, deadline=1): ...\n",
        encoding="utf-8",
    )
    code, result = _check(repo, capsys, "api-compatibility")
    assert code == 1
    findings = {f["metadata"]["symbol"]: f for f in result["findings"]}
    assert findings["demo.Client.close"]["type"] == "removed-symbol"
    assert "changed default" in findings["demo.Client.__init__"]["message"]
    assert "was removed" in findings["demo.Client.send"]["message"]
    assert snapshot.read_bytes() == original
    assert [f["fingerprint"] for f in result["findings"]] == [
        f["fingerprint"] for f in _check(repo, capsys, "api-compatibility")[1]["findings"]
    ]


def test_api_additions_pass_removed_module_fails(repo, capsys):
    _api_config(repo)
    source = repo.write("src/demo/client.py", "def call(a, *, key=False): ...\n")
    assert _cli(repo, capsys, "snapshot", "api")[0] == 0
    source.write_text("def call(a, b=None, *, extra=1, key=False): ...\ndef other(): ...\n", encoding="utf-8")
    assert _check(repo, capsys, "api-compatibility")[0] == 0
    source.unlink()
    code, result = _check(repo, capsys, "api-compatibility")
    assert code == 1
    assert {f["metadata"]["symbol"] for f in result["findings"]} == {"demo.client", "demo.client.call"}


@pytest.mark.parametrize(
    ("initializer", "symbol"),
    [
        ("from demo._implementation import run", "demo.run"),
        ("from demo import _implementation as implementation", "demo.implementation.run"),
        ("import demo._implementation as implementation", "demo.implementation.run"),
        ("from . import _implementation as implementation", "demo.implementation.run"),
    ],
)
def test_local_initializer_reexports_preserve_signatures(repo, capsys, initializer, symbol):
    _api_config(repo)
    repo.write("src/demo/__init__.py", initializer + "\n")
    source = repo.write("src/demo/_implementation.py", "def run(a): ...\n")
    assert _cli(repo, capsys, "snapshot", "api")[0] == 0
    symbols = json.loads((repo.root / ".pyrepnix-api.json").read_text())["symbols"]
    assert symbol in symbols
    assert _check(repo, capsys, "api-compatibility")[0] == 0
    source.write_text("def run(a, b): ...\n", encoding="utf-8")
    code, result = _check(repo, capsys, "api-compatibility")
    assert code == 1
    (finding,) = result["findings"]
    assert finding["metadata"]["symbol"] == symbol
    assert "required positional parameter 'b' was added" in finding["message"]


def test_api_snapshot_extension_matches_config_validation(repo, capsys):
    repo.write("pyrepnix.toml", '[api-compatibility]\npaths = ["src/demo"]\nbaseline = "snapshot.JSON"\n')
    assert _cli(repo, capsys, "snapshot", "api")[0] == 0
    assert (repo.root / "snapshot.JSON").is_file()
    assert _check(repo, capsys, "api-compatibility")[0] == 0


def test_api_missing_malformed_and_unsafe_snapshot(repo, capsys, tmp_path):
    _api_config(repo)
    assert _check(repo, capsys, "api-compatibility")[0] == 2
    reference = repo.write(".pyrepnix-api.json", '{"unrelated": true}')
    assert _check(repo, capsys, "api-compatibility")[0] == 2
    assert _cli(repo, capsys, "snapshot", "api", "--overwrite")[0] == 2
    assert json.loads(reference.read_text()) == {"unrelated": True}
    config = parse_config({"api-compatibility": {"paths": ["src/demo"], "baseline": "api.json"}})
    # Even an existing symlink to a repository file must not be replaced.
    (tmp_path / "api.json").symlink_to(reference)
    with pytest.raises(RegressionError, match="regular repository-relative"):
        write_api_snapshot(repo.root, config, overwrite=True)


def test_performance_threshold_and_findings(repo, capsys):
    _benchmark_config(repo)
    _benchmarks(repo, "before.json", ("test_speed[a]", 1.0), ("test_speed[b]", 2.0), ("slow", 1.0))
    _benchmarks(repo, "after.json", ("test_speed[a]", 1.1), ("test_speed[b]", 1.8), ("slow", 1.25), ("new", 10.0))
    code, result = _check(repo, capsys, "performance")
    assert code == 1
    (finding,) = result["findings"]
    assert finding["metadata"]["benchmark"] == "slow"
    assert "25.00%" in finding["message"]
    assert finding["metadata"]["baselineMeanSeconds"] == 1.0
    _benchmark_config(repo, threshold=25)
    assert _check(repo, capsys, "performance")[0] == 0
    code, out, _ = _cli(repo, capsys, "audit", "--format", "json")
    category = next(c for c in json.loads(out)["categories"] if c["category"] == "performance")
    assert code == 0 and category["coverage"] == "covered"


def test_benchmarks_require_distinct_files(repo, capsys):
    _benchmark_config(repo)
    _benchmarks(repo, "before.json", ("test_speed", 1.0))
    (repo.root / "after.json").hardlink_to(repo.root / "before.json")
    code, result = _check(repo, capsys, "performance")
    assert code == 2
    assert "must be different files" in result["message"]


@pytest.mark.parametrize(
    "measurement",
    [
        None,
        '{"benchmarks": []}',
        '{"benchmarks": [{"name":"test", "stats":{"mean":0}}]}',
        '{"benchmarks": [{"name":"other", "stats":{"mean":1}}]}',
        '{"benchmarks":[{"name":"test","stats":{"mean":1}}, {"name":"test","stats":{"mean":1}}]}',
    ],
)
def test_performance_incomplete_data_is_error(repo, capsys, measurement):
    _benchmark_config(repo)
    _benchmarks(repo, "before.json", ("test", 1.0))
    if measurement is not None:
        repo.write("after.json", measurement)
    code, result = _check(repo, capsys, "performance")
    assert code == 2 and result["status"] == "error"
