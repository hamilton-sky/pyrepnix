from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config


def run(root, capsys, *args, code=0):
    capsys.readouterr()
    actual = main(["-C", str(root), "check", "tests", *args, "--format", "json"])
    output = capsys.readouterr()
    assert actual == code, output
    return json.loads(output.out)


def test_directory_selection_and_path_isolation(repo, capsys):
    repo.write(
        "pyrepnix.toml",
        """
        [tests]
        import-path = ["tests/py-other"]
        [tests.suites."tests/py"]
        [tests.suites."tests/py/nested"]
        import-cwd = "tests/py"
        import-path = ["src"]
        [tests.suites."tests/py-other"]
    """,
    )
    repo.write("tests/py-other/suite_helper.py", "value = 17")
    repo.write("tests/py-other/test_pass.py", "from suite_helper import value")
    repo.write("tests/py/test_first.py", "from suite_helper import value")
    repo.write("tests/py/test_second.py", "import suite_helper")
    repo.write(
        "tests/py/nested/test_nested.py",
        """
        import os, demo
        assert os.path.basename(os.getcwd()) == 'py'
        assert demo.VALUE == 1
    """,
    )
    data = run(repo.root, capsys, "--isolated-imports", "./tests/py/", code=1)
    direct, nested = data["results"]
    assert direct["paths"] == ["tests/py/test_first.py", "tests/py/test_second.py"]
    assert direct["importPath"] == [] and direct["importCwd"] == "tests/py"
    assert direct["importFailures"] == [
        {"exception": "ModuleNotFoundError", "module": "suite_helper", "files": direct["paths"], "candidatePaths": []}
    ]
    assert direct["findings"][0]["metadata"]["reproduce"][-1] == "--isolated-imports=tests/py/test_first.py"
    assert nested["status"] == "pass" and nested["importSuite"] == "tests/py/nested"
    assert data["summary"]["testEvidence"] == "unknown"
    assert run(repo.root, capsys, "--isolated-imports=tests/py-other")["results"][0]["status"] == "pass"
    repo.write("tests/py/suite_helper.py", "value = 96")
    assert len(run(repo.root, capsys, "--isolated-imports=tests/py")["results"]) == 2


def test_read_only_candidates_grouped_failures_and_summary(repo, capsys):
    repo.write("pyrepnix.toml", '[tests.suites."tests"]')
    repo.write("tests/test_demo.py", "from pathlib import Path\nPath('side-effect').touch()\nimport demo")
    repo.write("tests/test_second.py", "from demo import VALUE")
    repo.write("tests/test_other.py", "raise RuntimeError('broken')")
    assert main(["-C", str(repo.root), "audit"]) == 0
    plan = run(repo.root, capsys, "--isolated-imports", "--plan")
    (task,) = plan["tasks"]
    assert task["candidatePaths"] == {"src": ["demo"]}
    assert task["importSuite"] == "tests" and task["importPath"] == []
    assert not (repo.root / "tests/side-effect").exists()
    data = run(repo.root, capsys, "--isolated-imports", code=1)
    groups = data["results"][0]["importFailures"]
    assert len(groups) == 2
    assert groups[0]["module"] == "demo" and len(groups[0]["files"]) == 2 and groups[0]["candidatePaths"] == ["src"]
    assert groups[1]["exception"] == "RuntimeError"
    assert main(["-C", str(repo.root), "check", "tests", "--isolated-imports"]) == 1
    text = capsys.readouterr().out
    assert "ModuleNotFoundError (demo)" in text and "Candidate search paths: src" in text


@pytest.mark.parametrize("target", ["tests/missing", "../tests", "/tests", "tes"])
def test_no_match_does_not_run_all(repo, capsys, target):
    data = run(repo.root, capsys, "--isolated-imports", target, code=2)
    assert data["summary"]["testEvidence"] == "incomplete"
    assert data["results"][0]["executed"] is False


def test_bad_suite_directory_is_incomplete_in_preview_and_run(repo, capsys):
    repo.write("pyrepnix.toml", '[tests.suites."tests"]\nimport-cwd = "missing"')
    assert not run(repo.root, capsys, "--isolated-imports", "--plan", code=2)["tasks"][0]["available"]
    assert not run(repo.root, capsys, "--isolated-imports", code=2)["results"][0]["executed"]


@pytest.mark.parametrize(
    "data",
    [
        {"tests": {"suites": {"../tests": {}}}},
        {"tests": {"suites": {"tests": {}, "tests/": {}}}},
        {"tests": {"suites": {"tests": {"import-path": "src"}}}},
        {"tests": {"suites": {"tests": {"importt-path": []}}}},
        {"probes": [{"command": ["python"]}]},
        {"probes": [{"id": "x", "command": []}]},
        {"probes": [{"id": "x", "command": "a", "cwd": "../"}]},
        {"probes": [{"id": "x", "command": "a", "platforms": ["darwin"]}]},
        {"probes": [{"id": "x", "command": "a", "env": {"x": 3}}]},
        {"probes": [{"id": "x", "command": "a", "timeout-seconds": 0}]},
        {"probes": [{"id": "x", "command": "a"}] * 2},
    ],
)
def test_invalid_diagnostic_configuration(data):
    with pytest.raises(ConfigError):
        parse_config(data)


def test_platform_probe_opt_in_environment_and_replay(repo, capsys, monkeypatch):
    monkeypatch.setattr("pyrepnix.providers.probes.platform.system", lambda: "Darwin")
    repo.write(
        "pyrepnix.toml",
        """
        [tests]
        command = ["{python}", "should_not_run.py"]
        [[probes]]
        id = "encoding"
        cwd = "tests"
        command = ["{python}", "print_prompt.py"]
        env = { PYTHONIOENCODING = "cp1252:strict", MY_TEST_VAR = "private-value" }
        platforms = ["macos"]
        [[probes]]
        id = "windows-only"
        platforms = ["windows"]
        command = ["absent-probe"]
    """,
    )
    repo.write(
        "tests/print_prompt.py",
        """
        from pathlib import Path
        import os
        assert os.environ["MY_TEST_VAR"] == "private-value"
        Path("marker").touch()
        print(chr(0x2714))
    """,
    )
    assert main(["-C", str(repo.root), "audit"]) == 0
    plan = run(repo.root, capsys, "--probes", "--plan")
    assert len(plan["tasks"]) == 2 and plan["tasks"][1]["skipped"]
    assert not (repo.root / "tests/marker").exists()
    data = run(repo.root, capsys, "--probes", code=1)
    assert (repo.root / "tests/marker").exists() and "private-value" not in json.dumps(data)
    assert "MY_TEST_VAR" not in os.environ
    failed, skipped = data["results"]
    assert skipped["status"] == "skipped" and not skipped["executed"]
    assert "UnicodeEncodeError" in failed["findings"][0]["message"]
    repo.write("tests/print_prompt.py", "print('safe')")
    selected = run(repo.root, capsys, "--probes=encoding")
    assert selected["summary"]["testEvidence"] == "unknown"
    assert [r["provider"] for r in selected["results"]] == ["probe/encoding"]
    assert run(repo.root, capsys, "--probes=typo", code=2)["summary"]["errors"] == 1


def test_probes_are_separate_from_regular_checks_and_time_out(repo, capsys):
    repo.write(
        "pyrepnix.toml",
        """
        [[probes]]
        id = "slow"
        timeout-seconds = 1
        command = ["{python}", "-c", "import time; time.sleep(20)"]
        [[probes]]
        id = "missing"
        command = ["missing-command"]
    """,
    )
    plan = run(repo.root, capsys, "--plan", code=2)
    assert all("probe" not in row for row in plan["tasks"])
    data = run(repo.root, capsys, "--probes", code=2)
    rows = {row["probe"]: row for row in data["results"]}
    assert not rows["missing"]["available"] and not rows["missing"]["executed"]
    assert rows["slow"]["incomplete"] and "timed out" in rows["slow"]["message"]
    for args in [["--isolated-imports"], ["--prune-baseline"], ["--changed"]]:
        with pytest.raises(SystemExit) as e:
            main(["check", "--probes", *args])
        assert e.value.code == 2


def test_cp1252_pipe_still_emits_valid_json(tmp_path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\nversion='1'\n")
    (tmp_path / "pyrepnix.toml").write_text(
        "[tests]\ncommand = " + json.dumps([sys.executable, "-c", "print('✔ 🚀')"], ensure_ascii=False),
        encoding="utf-8",
    )
    args = [sys.executable, "-m", "pyrepnix", "-C", str(tmp_path), "check", "tests"]
    env = {**os.environ, "PYTHONIOENCODING": "cp1252:strict"}
    assert "test evidence unknown" in subprocess.check_output(args, env=env, encoding="cp1252")
    raw = subprocess.check_output([*args, "--format", "json"], env=env, encoding="cp1252")
    assert "✔ 🚀" in json.loads(raw)["results"][0]["command"][-1]


def test_summary_evidence_states_and_counts(tmp_path, capsys):
    runner = tmp_path / "runner.py"
    runner.write_text("print('999 passed')")
    config = tmp_path / "pyrepnix.toml"
    command = "[tests]\ncommand = " + json.dumps([sys.executable, "runner.py"])
    config.write_text(command)
    data = run(tmp_path, capsys)
    assert data["summary"]["testEvidence"] == data["results"][0]["testEvidence"] == "unknown"
    assert data["summary"]["testCounts"] is None
    config.write_text(command + '\nreport = "stats.json"')
    data = run(tmp_path, capsys, code=2)
    assert data["summary"]["testEvidence"] == data["results"][0]["testEvidence"] == "incomplete"
    counts = {"passed": 4, "skipped": 1, "errored": 0, "failed": 0, "collected": 5}
    runner.write_text(f"from pathlib import Path\nPath('stats.json').write_text({json.dumps(counts)!r})")
    data = run(tmp_path, capsys)
    assert data["summary"]["testEvidence"] == data["results"][0]["testEvidence"] == "verified"
    assert data["summary"]["testCounts"] == dict(counts, executed=4)
    for fmt in ("text", "markdown"):
        assert main(["check", "tests", "-C", str(tmp_path), "--format", fmt]) == 0
        assert "test evidence verified (4 executed, 1 skipped" in capsys.readouterr().out


def test_import_history_only_reuses_matching_selection(repo, capsys):
    repo.write("tests/test_other.py", "import non_existent_module")
    data = run(repo.root, capsys, "--isolated-imports", code=1)
    saved = repo.write("previous.json", json.dumps(data))
    plan = run(repo.root, capsys, "--isolated-imports", "--plan", "--history", str(saved))
    task = plan["tasks"][0]
    assert task["previousFailures"][0]["module"] == "non_existent_module"
    assert task["estimatedDurationMs"] == data["results"][0]["durationMs"]
    plan = run(repo.root, capsys, "--isolated-imports=tests/test_demo.py", "--plan", "--history", str(saved))
    assert "previousFailures" not in plan["tasks"][0] and plan["tasks"][0]["estimatedDurationMs"] is None


def test_evidence_tracks_partial_and_mixed_scopes(repo):
    from pyrepnix.check import HealthRun
    from pyrepnix.core.models import HealthResult, TestCounts
    from pyrepnix.repository.detect import detect_repository

    a = HealthResult("pytest", "pytest", "tests", "pass", test_counts=TestCounts(2, 1, 0, 0, 1), scope="a")
    b = HealthResult("pytest", "pytest", "tests", "fail", test_counts=TestCounts(3, 2, 1, 0, 0), scope="b")
    health = HealthRun(detect_repository(repo.root), [a, b], 1)
    summary = health.to_dict()["summary"]
    assert summary["testEvidence"] == "verified" and summary["exitCode"] == 1
    assert summary["testCounts"] == {
        "collected": 5,
        "passed": 3,
        "failed": 1,
        "errored": 0,
        "skipped": 1,
        "executed": 4,
    }
    b.test_counts = None
    assert health.test_evidence == "unknown"
    b.status = "warn"
    assert health.test_evidence == "incomplete"
    b.status = "pass"
    health.missing_required = ["tests@c"]
    assert health.test_evidence == "incomplete"


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), 10**100])
def test_invalid_deadline_does_not_launch(tmp_path, timeout):
    from pyrepnix.runners.command import run_command

    result = run_command([sys.executable, "-c", "open('ran','w').close()"], tmp_path, timeout)
    assert result.spawn_error and result.exit_code is None
    assert not (tmp_path / "ran").exists()


def test_malformed_process_inputs_are_reported(tmp_path):
    from pyrepnix.runners.command import run_command

    for argv in ([], [sys.executable, "bad\0argument"]):
        assert run_command(argv, tmp_path, 1).spawn_error
