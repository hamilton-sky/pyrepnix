from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config

GOOD = {"collected": 2, "passed": 1, "failed": 0, "errored": 0, "skipped": 1}


def configure(root: Path, code: str, file: str | None = "out.json", minimum: int = 1) -> None:
    (root / "runner.py").write_text("from pathlib import Path\n" + code, encoding="utf-8")
    config = f"[tests]\ncommand = {json.dumps([sys.executable, 'runner.py'])}\n"
    if file:
        config += f'report = "{file}"\nmin-executed = {minimum}\n'
    (root / "pyrepnix.toml").write_text(config, encoding="utf-8")


def check(root, capsys, expected=0, *args):
    code = main(["-C", str(root), "check", "tests", "--format", "json", *args])
    printed = capsys.readouterr()
    assert code == expected, printed
    (result,) = json.loads(printed.out)["results"]
    return result


def emit(data, file="out.json"):
    text = data if isinstance(data, str) else json.dumps(data)
    return f"Path('{file}').write_text({text!r}, encoding='utf-8')"


def test_unknown_count_is_explicit_and_stdout_is_ignored(tmp_path, capsys):
    configure(tmp_path, "print('Ran 42 tests, 42 passed')", None)
    result = check(tmp_path, capsys)
    assert result["testCounts"] is None
    assert result["message"] == "command passed, test count unknown"
    assert result["executed"] and result["available"] and result["configured"]
    assert main(["-C", str(tmp_path), "check", "tests"]) == 0
    assert result["message"] in capsys.readouterr().out


@pytest.mark.parametrize(
    "data",
    [
        {"collected": 0, "passed": 0, "failed": 0, "errored": 0, "skipped": 0},
        dict(GOOD, passed=0, skipped=2),
        dict(GOOD, passed=True),
        dict(GOOD, passed=3),
        dict(GOOD, skipped=-1),
        "bad JSON",
        [],
        {},
    ],
)
def test_zero_skipped_or_malformed_is_incomplete(tmp_path, capsys, data):
    configure(tmp_path, emit(data))
    row = check(tmp_path, capsys, 2)
    assert row["incomplete"] and row["executed"] and row["status"] == "error"
    if row["testCounts"]:
        assert row["testCounts"]["executed"] == 0


def test_missing_stale_and_rewritten_identical_report(tmp_path, capsys):
    configure(tmp_path, "print('1 passed')")
    assert "missing" in check(tmp_path, capsys, 2)["message"]
    configure(tmp_path, emit(GOOD))
    assert check(tmp_path, capsys)["testCounts"] == dict(GOOD, executed=1)
    configure(tmp_path, "print('1 passed')")
    result = check(tmp_path, capsys, 2)
    assert "stale" in result["message"] and result["testCounts"] is None
    assert (tmp_path / "out.json").is_file()
    configure(tmp_path, emit(GOOD))
    assert check(tmp_path, capsys)["testCounts"]["passed"] == 1
    configure(tmp_path, emit(GOOD), minimum=2)
    assert "required at least 2" in check(tmp_path, capsys, 2)["message"]


def test_report_failures_and_command_failures_both_count(tmp_path, capsys):
    configure(tmp_path, emit(dict(GOOD, passed=0, failed=1)))
    assert check(tmp_path, capsys, 1)["testCounts"]["failed"] == 1
    configure(tmp_path, emit(GOOD) + "\nraise SystemExit(7)")
    result = check(tmp_path, capsys, 1)
    assert result["testCounts"]["passed"] == 1 and "exit 7" in result["findings"][0]["message"]
    configure(tmp_path, "raise SystemExit(1)")
    assert check(tmp_path, capsys, 2)["findings"]


def test_junit_nested_suites_namespaces_and_counts(tmp_path, capsys):
    xml = """<testsuites xmlns="urn:junit" tests="4">
        <testsuite tests="2"><testcase/><testcase><skipped/></testcase></testsuite>
        <testsuite tests="2" failures="1" errors="1">
          <testcase><failure/></testcase><testcase><error/></testcase>
        </testsuite></testsuites>"""
    configure(tmp_path, emit(xml, "out.xml"), "out.xml")
    assert check(tmp_path, capsys, 1)["testCounts"] == {
        "collected": 4,
        "passed": 1,
        "failed": 1,
        "errored": 1,
        "skipped": 1,
        "executed": 3,
    }
    assert main(["-C", str(tmp_path), "check", "tests"]) == 1
    assert "3 of 4 executed" in capsys.readouterr().out


@pytest.mark.parametrize(
    "xml",
    [
        '<testsuite tests="1" skipped="1"/>',
        '<testsuite tests="0"/>',
        '<testsuite tests="2"><testcase/></testsuite>',
        "<testsuite><testcase><skipped/><error/></testcase></testsuite>",
        '<!DOCTYPE testsuite><testsuite tests="1"/>',
        "<invalid/>",
        "<testsuite>",
    ],
)
def test_invalid_or_empty_junit(tmp_path, capsys, xml):
    configure(tmp_path, emit(xml, "out.xml"), "out.xml")
    assert check(tmp_path, capsys, 2)["incomplete"]


def test_no_custom_command_cannot_silently_disable_minimum(tmp_path, capsys):
    (tmp_path / "pyproject.toml").write_text('[tool.pyrepnix.tests]\nreport = "out.json"')
    row = check(tmp_path, capsys, 2)
    assert not row["available"] and not row["executed"]


@pytest.mark.parametrize(
    "tests",
    [
        {"min-executed": 1},
        {"report": "../out.json"},
        {"report": "data.csv"},
        {"report": "out.json", "min-executed": True},
        {"report": "out.xml", "min-executed": 0},
        {"import-path": [12]},
        {"import-cwd": ".."},
    ],
)
def test_bad_config(tests):
    with pytest.raises(ConfigError):
        parse_config({"tests": tests})


def test_isolation_audit_preview_and_replay(tmp_path, capsys, monkeypatch):
    configure(tmp_path, "raise AssertionError('must not run suite')", None)
    tests = tmp_path / "tests"
    tests.mkdir()
    source = tmp_path / "src"
    source.mkdir()
    (source / "helper.py").write_text("value = 42")
    (tests / "test_a.py").write_text("import sys, pathlib\nsys.path.append('src')\npathlib.Path('marker').touch()")
    (tests / "test_b.py").write_text("import helper\nassert helper.value == 42")
    monkeypatch.setenv("PYTHONPATH", str(source))
    assert main(["-C", str(tmp_path), "audit"]) == 0
    assert main(["-C", str(tmp_path), "check", "tests", "--plan", "--isolated-imports"]) == 0
    capsys.readouterr()
    marker = tmp_path / "marker"
    assert not marker.exists()
    row = check(tmp_path, capsys, 1, "--isolated-imports")
    (failure,) = row["findings"]
    assert marker.exists() and failure["file"] == "tests/test_b.py"
    assert "ModuleNotFoundError" in failure["message"]
    assert len(row["commands"]) == 2
    marker.unlink()
    assert main(["-C", str(tmp_path), *failure["metadata"]["reproduce"][1:]]) == 1
    assert "--isolated-imports=tests/test_b.py" in capsys.readouterr().out and not marker.exists()
    with (tmp_path / "pyrepnix.toml").open("a") as f:
        f.write('import-path = ["src"]\nimport-cwd = "tests"\n')
    assert check(tmp_path, capsys, 0, "--isolated-imports")["status"] == "pass"
    assert (tests / "marker").exists()


def test_package_relative_imports_and_utf8_failure(tmp_path, capsys):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "__init__.py").touch()
    (tests / "helpers.py").write_text("value = 3")
    (tests / "test_ok.py").write_text("from .helpers import value\nassert value == 3")
    assert check(tmp_path, capsys, 0, "--isolated-imports")["status"] == "pass"
    (tests / "test_err.py").write_text("raise ValueError('café')", encoding="utf-8")
    row = check(tmp_path, capsys, 1, "--isolated-imports")
    assert "café" in row["findings"][0]["message"]
    assert check(tmp_path, capsys, 2, "--isolated-imports=wrong.py")["incomplete"]


@pytest.mark.skipif(os.name == "nt", reason="unprivileged symlinks not always supported")
def test_report_cannot_follow_link_outside_repo(tmp_path, capsys):
    root = tmp_path / "project"
    root.mkdir()
    (tmp_path / "external").write_text(json.dumps(GOOD))
    (root / "out.json").symlink_to(tmp_path / "external")
    configure(root, "Path('started').touch()")
    assert check(root, capsys, 2)["incomplete"] and not (root / "started").exists()
