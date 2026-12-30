from __future__ import annotations

import json
import stat
import sys

import pytest

from pyrepnix.cli import main


def run(repo, capsys, *args: str) -> tuple[int, dict]:
    code = main(["-C", str(repo.root), "check", "--format", "json", *args])
    return code, json.loads(capsys.readouterr().out)


def real_pytest(repo) -> None:
    script = repo.root / ".venv" / "bin" / "pytest"
    script.write_text(f"#!{sys.executable}\nimport pytest\nraise SystemExit(pytest.main())\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


@pytest.mark.parametrize("body", ["# No test cases\n", "import pytest\n@pytest.mark.skip\ndef test_bad(): pass\n"])
def test_incomplete_pytest_keeps_existing_baseline(repo, capsys, monkeypatch, body):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    repo.tool("ruff", stdout="[]")
    real_pytest(repo)
    test_file = repo.write("tests/test_demo.py", "def test_bad(): assert False\n")
    assert main(["-C", str(repo.root), "check", "--write-baseline"]) == 0
    capsys.readouterr()
    baseline = repo.root / ".pyrepnix-baseline.json"
    before = baseline.read_bytes()

    test_file.write_text(body)
    code, report = run(repo, capsys)
    assert code == 2
    assert report["summary"]["testEvidence"] == "incomplete"
    assert report["summary"]["resolvedFindings"] is None
    result = next(r for r in report["results"] if r["provider"] == "pytest")
    assert result["status"] == "error" and result["incomplete"]
    assert result["testCounts"]["executed"] == 0

    for option in ("--write-baseline", "--prune-baseline"):
        assert main(["-C", str(repo.root), "check", option]) == 2
        assert baseline.read_bytes() == before


def test_inactive_previously_baselined_test_provider_cannot_be_pruned(repo, capsys):
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest", stdout="FAILED tests/test_demo.py::test_bad - assertion error\n", exit_code=1)
    assert main(["-C", str(repo.root), "check", "--write-baseline"]) == 0
    capsys.readouterr()
    baseline = repo.root / ".pyrepnix-baseline.json"
    before = baseline.read_bytes()
    repo.write("pyrepnix.toml", '[providers]\ndisable = ["pytest"]\n')

    code, report = run(repo, capsys)
    assert code == 2
    assert report["summary"]["resolvedFindings"] is None
    assert report["summary"]["testEvidence"] == "incomplete"
    for option in ("--write-baseline", "--prune-baseline"):
        assert main(["-C", str(repo.root), "check", option]) == 2
        assert baseline.read_bytes() == before


def test_unverified_pytest_cannot_clear_baseline_findings(repo, capsys):
    repo.tool("ruff", stdout="[]")
    repo.tool("pytest", stdout="FAILED tests/test_demo.py::test_bad - assertion error\n", exit_code=1)
    assert main(["-C", str(repo.root), "check", "--write-baseline"]) == 0
    capsys.readouterr()
    baseline = repo.root / ".pyrepnix-baseline.json"
    before = baseline.read_bytes()
    repo.tool("pytest", stdout="1 passed")
    code, report = run(repo, capsys)
    assert code == 2 and report["summary"]["resolvedFindings"] is None
    assert report["summary"]["testEvidence"] == "incomplete"
    for option in ("--write-baseline", "--prune-baseline"):
        assert main(["-C", str(repo.root), "check", option]) == 2
        assert baseline.read_bytes() == before


def hypothesis_project(repo) -> None:
    repo.write("requirements-dev.txt", "hypothesis\n")
    repo.write("tests/test_demo.py", "from hypothesis import given\n")
    repo.tool("ruff", stdout="[]")
    script = repo.root / ".venv" / "bin" / "pytest"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os\nfrom pathlib import Path\n"
        "if '_pyrepnix_run_evidence' in os.environ.get('PYTEST_PLUGINS', ''):\n"
        "    (Path(os.environ['PYTHONPATH'].split(os.pathsep)[0]) / 'calls-1.jsonl').write_text("
        "json.dumps([str(Path('tests/test_demo.py').resolve()), True]) + '\\n')\n"
        "    for report in ('started', 'executed', 'property'):\n"
        "        (Path(os.environ['PYTHONPATH'].split(os.pathsep)[0]) / report).touch()\n"
        "print('FAILED tests/test_demo.py::test_property - x')\n"
        "raise SystemExit(1)\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


def test_property_selection_runs_pytest_and_preserves_fingerprint(repo, capsys):
    hypothesis_project(repo)
    code, report = run(repo, capsys, "property-testing")
    assert code == 1
    (result,) = report["results"]
    assert result["provider"] == "pytest" and result["category"] == "property-testing"
    (selected,) = result["findings"]
    assert selected["category"] == "property-testing"

    repo.write("pyrepnix.toml", '[categories]\nproperty-testing = "required"\n')
    code, report = run(repo, capsys)
    assert code == 1
    (result,) = [r for r in report["results"] if r["provider"] == "pytest"]
    assert result["findings"][0]["fingerprint"] == selected["fingerprint"]
    assert result["category"] == "tests"


def test_required_property_testing_requires_runnable_pytest(repo, capsys):
    hypothesis_project(repo)
    repo.write("pyrepnix.toml", '[categories]\nproperty-testing = "required"\n[providers]\ndisable = ["pytest"]\n')
    code, report = run(repo, capsys)
    assert code == 2 and report["summary"]["missingRequired"] == ["property-testing"]
    assert main(["-C", str(repo.root), "audit", "--format", "json"]) == 2
    audit = json.loads(capsys.readouterr().out)
    row = next(c for c in audit["categories"] if c["category"] == "property-testing")
    assert row["coverage"] == "partial"


def test_optional_property_testing_does_not_override_tests_off(repo, capsys):
    hypothesis_project(repo)
    repo.write("pyrepnix.toml", '[categories]\ntests = "off"\n')
    code, report = run(repo, capsys)
    assert code == 0
    assert not any(r["provider"] == "pytest" for r in report["results"])
    assert run(repo, capsys, "property-testing")[0] == 1


def test_property_testing_scopes_do_not_run_unrelated_tests(repo, capsys):
    hypothesis_project(repo)
    project = repo.root / "pyproject.toml"
    with project.open("a") as file:
        file.write('\n[tool.uv.workspace]\nmembers = ["packages/*"]\n')
    repo.write("packages/member/pyproject.toml", '[project]\nname="member"\nversion="0.1.0"')
    repo.write("packages/member/tests/test_extra.py", "def test_extra(): pass\n")
    repo.write("pyrepnix.toml", '[scopes."packages/member".categories]\ntests = "off"\n')
    code, report = run(repo, capsys, "property-testing")
    assert code == 1
    (result,) = report["results"]
    assert result["scope"] == "."


def test_property_and_other_tests_share_coverage_run(repo, capsys):
    hypothesis_project(repo)
    repo.write("requirements-dev.txt", "hypothesis\ncoverage\n")
    repo.write(".coveragerc", "[report]\nfail_under=30\n")
    script = repo.root / ".venv" / "bin" / "coverage"
    log = repo.root / "calls.log"
    script.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\nfrom pathlib import Path\n"
        f"with Path({str(log)!r}).open('a') as f: f.write(sys.argv[1] + '\\n')\n"
        "if sys.argv[1] == 'run':\n"
        "    for report in ('started', 'executed', 'property'):\n"
        "        (Path(os.environ['PYTHONPATH'].split(os.pathsep)[0]) / report).touch()\n"
        "    print('FAILED tests/test_demo.py::test_property - x')\n"
        "    raise SystemExit(1)\n"
        "print('80')\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    repo.write("pyrepnix.toml", '[categories]\ntests = "off"\nproperty-testing = "required"\n')
    code, report = run(repo, capsys)
    assert code == 1
    assert {r["category"] for r in report["results"] if r["provider"] in ("pytest", "coverage")} == {
        "property-testing",
        "coverage",
    }
    assert log.read_text().splitlines() == ["run", "report"]


def test_real_failing_hypothesis_example(repo, capsys, monkeypatch):
    pytest.importorskip("hypothesis")
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    hypothesis_project(repo)
    real_pytest(repo)
    repo.write(
        "tests/test_demo.py",
        """
        from hypothesis import given
        from hypothesis.strategies import integers

        @given(integers())
        def test_bad(value):
            assert value != 0
        """,
    )
    code, report = run(repo, capsys, "property-testing")
    assert code == 1
    assert report["summary"]["testEvidence"] == "verified"
    (result,) = report["results"]
    assert result["findings"]


@pytest.mark.parametrize(
    "body",
    [
        "import unittest\n",
        "import unittest\n@unittest.skip('off')\nclass Case(unittest.TestCase):\n    def test_ok(self): pass\n",
    ],
)
def test_unittest_zero_executed_and_stable_replay(repo, capsys, body):
    repo.write("pyproject.toml", '[project]\nname="demo"\nversion="1"\n')
    repo.write("tests/__init__.py", "")
    repo.write("tests/test_demo.py", body)
    code, report = run(repo, capsys, "tests")
    assert code == 2
    (result,) = report["results"]
    assert result["testCounts"]["executed"] == 0
    assert result["status"] == "error"
    assert result["command"][1:] == ["-m", "unittest", "discover"]
    (actual,) = result["commands"]
    assert actual[1].endswith("_unittest_worker.py") and actual[2].endswith(".json")


@pytest.mark.parametrize("selection", ["normal", "excluded", "skipped"])
def test_required_property_testing_verifies_execution(repo, capsys, monkeypatch, selection):
    pytest.importorskip("hypothesis")
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    hypothesis_project(repo)
    real_pytest(repo)
    repo.write("tests/test_demo.py", "def test_normal(): pass\n")
    property_path = "tests/properties/test_property.py"
    skip = "@pytest.mark.skip\n" if selection == "skipped" else ""
    repo.write(
        property_path,
        "import pytest\nfrom hypothesis import given\nfrom hypothesis.strategies import integers\n"
        + skip
        + "@given(integers())\ndef test_property(value):\n    assert isinstance(value, int)\n",
    )
    if selection == "excluded":
        with (repo.root / "pyproject.toml").open("a") as config_file:
            config_file.write('\n[tool.pytest.ini_options]\ntestpaths = ["tests/test_demo.py"]\n')
    repo.write("pyrepnix.toml", '[categories]\nproperty-testing = "required"\n')
    code, report = run(repo, capsys)
    (result,) = [r for r in report["results"] if r["provider"] == "pytest"]
    assert code == (0 if selection == "normal" else 2)
    if selection == "normal":
        assert result["testCounts"]["passed"] == 2
    else:
        assert result["status"] == "error"
        assert "No Hypothesis property test executed" in result["message"]


def test_existing_ordinary_failure_does_not_hide_unexecuted_required_property(repo, capsys, monkeypatch):
    pytest.importorskip("hypothesis")
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    hypothesis_project(repo)
    real_pytest(repo)
    repo.write("tests/test_demo.py", "def test_normal(): assert False\n")
    repo.write(
        "tests/test_property.py",
        "from hypothesis import given\nfrom hypothesis.strategies import integers\n"
        "@given(integers())\ndef test_property(value): assert isinstance(value, int)\n",
    )
    repo.write("pyrepnix.toml", '[categories]\nproperty-testing = "required"\n')
    assert main(["-C", str(repo.root), "check", "--write-baseline"]) == 0
    capsys.readouterr()
    with (repo.root / "pyproject.toml").open("a") as config_file:
        config_file.write('\n[tool.pytest.ini_options]\ntestpaths = ["tests/test_demo.py"]\n')
    code, report = run(repo, capsys)
    assert code == 2
    assert report["summary"]["existingFindings"] == 1
    assert report["summary"]["testEvidence"] == "incomplete"
    assert report["summary"]["resolvedFindings"] is None
