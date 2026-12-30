from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

from pyrepnix.cli import main

CATEGORIES = {
    "interactions": "playwright-interactions",
    "visual-regression": "playwright-visual",
    "runtime-accessibility": "playwright-accessibility",
}
PASS_REPORT = '<testsuite tests="1" failures="0" errors="0" skipped="0"><testcase/></testsuite>'
FAIL_REPORT = '<testsuite tests="1" failures="1" errors="0" skipped="0"><testcase><failure/></testcase></testsuite>'
SKIP_REPORT = '<testsuite tests="1" failures="0" errors="0" skipped="1"><testcase><skipped/></testcase></testsuite>'


def _configure(repo, category):
    repo.write("pyrepnix.toml", f'[browser]\nengine = "firefox"\n{category} = ["tests/ui"]\n')
    repo.write("tests/ui/test_page.py", "def test_ok(): pass\n")


def _pytest(repo, body):
    script = repo.write(
        ".venv/bin/pytest",
        f"#!{sys.executable}\n"
        "import os, sys, pathlib, time\n"
        "assert os.environ['PYTEST_ADDOPTS'] == ''\n"
        "assert '-o' in sys.argv and 'addopts=' in sys.argv\n"
        "assert '--browser=firefox' in sys.argv\n"
        "assert sys.argv[-2:] == ['--', str(pathlib.Path.cwd() / 'tests/ui')]\n"
        "report = pathlib.Path(next(arg.split('=', 1)[1] for arg in sys.argv if arg.startswith('--junitxml=')))\n"
        "output = pathlib.Path(next(arg.split('=', 1)[1] for arg in sys.argv if arg.startswith('--output=')))\n"
        "assert not report.exists() and not report.is_relative_to(pathlib.Path.cwd())\n"
        "assert output.parent == report.parent and not output.exists()\n"
        "assert (report.parent / '_pyrepnix_browser_evidence.py').is_file()\n"
        "with pathlib.Path('runs').open('a') as stream: stream.write(str(report) + '\\n')\n" + body,
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


def _cli(repo, capsys, *args):
    status = main(["-C", str(repo.root), "--no-color", *args, "--format", "json"])
    return status, json.loads(capsys.readouterr().out)


def _check(repo, capsys, category):
    status, report = _cli(repo, capsys, "check", category, "--cache")
    (result,) = report["results"]
    return status, result


@pytest.mark.parametrize("category", CATEGORIES)
def test_browser_suite_uses_fresh_private_selected_tests(repo, capsys, monkeypatch, category):
    _configure(repo, category)
    monkeypatch.setenv("PYTEST_ADDOPTS", "--snapshot-update --junitxml=outside.xml tests")
    _pytest(
        repo,
        f"report.write_text({PASS_REPORT!r})\n(report.parent / 'browser-executed').touch()\n",
    )
    assert _cli(repo, capsys, "audit")[0] == 0
    assert _cli(repo, capsys, "check", category, "--plan")[0] == 0
    assert not (repo.root / "runs").exists()
    for _ in range(2):
        status, result = _check(repo, capsys, category)
        assert status == 0
        assert result["provider"] == CATEGORIES[category]
        assert result["category"] == category
        assert result["testCounts"]["executed"] == 1
    runs = (repo.root / "runs").read_text().splitlines()
    assert len(set(runs)) == len(runs) == 2
    assert not any(Path(path).exists() for path in runs)
    assert not (repo.root / "outside.xml").exists()


@pytest.mark.parametrize("category", CATEGORIES)
def test_browser_failure_attributed_to_browser_provider(repo, capsys, category):
    _configure(repo, category)
    _pytest(
        repo,
        f"report.write_text({FAIL_REPORT!r})\n"
        "(report.parent / 'browser-executed').touch()\n"
        "print('FAILED tests/ui/test_page.py::test_ok - failed assertion')\n"
        "sys.exit(1)\n",
    )
    status, result = _check(repo, capsys, category)
    assert status == 1
    (finding,) = result["findings"]
    assert finding["provider"] == CATEGORIES[category]
    assert finding["category"] == category
    assert finding["file"] == "tests/ui/test_page.py"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("", "missing private pytest report"),
        (f"report.write_text({PASS_REPORT!r})\n", "No Playwright browser fixture"),
        (f"report.write_text({SKIP_REPORT!r})\n", "No Playwright browser fixture"),
        ("sys.exit(4)\n", "exited with code 4"),
        (
            f"report.write_text({FAIL_REPORT!r})\n(report.parent / 'browser-executed').touch()\n",
            "contradicts",
        ),
    ],
)
def test_browser_without_valid_live_evidence_is_error(repo, capsys, body, message):
    _configure(repo, "interactions")
    _pytest(repo, body)
    status, result = _check(repo, capsys, "interactions")
    assert status == 2
    assert result["status"] == "error"
    assert message in result["message"]


def test_browser_missing_path_does_not_run_fallback(repo, capsys):
    _configure(repo, "interactions")
    (repo.root / "tests/ui/test_page.py").unlink()
    (repo.root / "tests/ui").rmdir()
    _pytest(repo, "raise AssertionError('should not start')\n")
    status, result = _check(repo, capsys, "interactions")
    assert status == 2
    assert "Missing browser suite path" in result["message"]
    assert not (repo.root / "runs").exists()


@pytest.mark.parametrize("selected", ["tests/ui", "tests/ui/member"])
def test_browser_suite_does_not_execute_disabled_member(repo, capsys, selected):
    repo.write("tests/ui/member/pyproject.toml", '[project]\nname = "member"\n')
    repo.write("tests/ui/member/test_page.py", "def test_ok(): pass\n")
    repo.write(
        "pyrepnix.toml",
        f'[browser]\ninteractions = ["{selected}"]\n[scopes."tests/ui/member".categories]\ninteractions = "off"\n',
    )
    _pytest(repo, "raise AssertionError('should not start')\n")
    status, result = _check(repo, capsys, "interactions")
    assert status == 2
    assert "disabled scope" in result["message"]
    assert not (repo.root / "runs").exists()


def test_browser_timeout_is_incomplete(repo, capsys):
    _configure(repo, "interactions")
    with (repo.root / "pyrepnix.toml").open("a") as handle:
        handle.write("\n[tests]\ntimeout-seconds = 1\n")
    _pytest(repo, "time.sleep(20)\n")
    status, result = _check(repo, capsys, "interactions")
    assert status == 2
    assert result["status"] == "error"
    assert "timed out" in result["message"]
