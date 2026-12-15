"""Gaps found by running pyrepnix 0.2.0 `setup --yes` then `check` on a real repository."""

from __future__ import annotations

import json
import stat
import sys

import pytest

from pyrepnix.cli import main
from pyrepnix.config.settings import ConfigError, parse_config
from pyrepnix.repository.toml import loads_toml

BARE = """
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "demo"
version = "1.0.0"
description = "Demo"
readme = "README.md"
license = "MIT"
dependencies = []
"""


def run(repo, capsys, *args: str) -> tuple[int, str]:
    code = main(["--no-color", "-C", str(repo.root), *args])
    return code, capsys.readouterr().out


def categories(repo, capsys) -> dict[str, dict]:
    code, out = run(repo, capsys, "audit", "--format", "json")
    assert code in (0, 1)
    return {c["category"]: c for c in json.loads(out)["categories"]}


def path_tool(tmp_path, monkeypatch, name: str, stdout: str = "", exit_code: int = 0) -> None:
    """A tool on PATH, outside the project's .venv: like `pip install --user mypy`."""
    bin_dir = tmp_path.parent / f"{tmp_path.name}-bin"
    bin_dir.mkdir(exist_ok=True)
    script = bin_dir / name
    script.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stdout.write({stdout!r})\nsys.exit({exit_code})\n", encoding="utf-8"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(bin_dir))


# --- setup's sections make check run the tools -----------------------------------------------------


def test_tools_on_path_count_once_setup_configured_them(repo, tmp_path, monkeypatch, capsys) -> None:
    repo.write("pyproject.toml", BARE)
    path_tool(tmp_path, monkeypatch, "mypy")
    path_tool(tmp_path, monkeypatch, "ruff", stdout="[]")
    repo.tool("python")  # the fake installer: `python -m pip install ...` does nothing
    before = categories(repo, capsys)
    assert before["types"]["coverage"] == "missing"  # mypy on PATH alone is not the project's tooling
    assert run(repo, capsys, "setup", "--yes", "--select", "mypy,ruff-format")[0] == 0
    after = categories(repo, capsys)
    assert after["types"]["coverage"] == "covered"
    assert after["format"]["coverage"] == "covered"
    _, out = run(repo, capsys, "check", "types", "--format", "json")
    assert [r["status"] for r in json.loads(out)["results"]] == ["pass"]


def test_setup_points_mypy_at_the_packages(repo, capsys) -> None:
    repo.write("pyproject.toml", BARE)
    (repo.root / "src").rename(repo.root / "srcx")
    repo.write("pkg/__init__.py", "")
    repo.write("tool.py", "X = 1\n")
    repo.write("plans/a/test_edge.py", "X = 1\n")
    repo.write("plans/b/test_edge.py", "X = 1\n")
    repo.tool("python")
    assert run(repo, capsys, "setup", "--yes", "--select", "mypy")[0] == 0
    mypy = loads_toml((repo.root / "pyproject.toml").read_text())["tool"]["mypy"]
    assert sorted(mypy["files"]) == ["pkg", "tool.py"]


def test_the_planned_mypy_section_names_the_files(repo, capsys) -> None:
    repo.write("pyproject.toml", BARE)
    _, out = run(repo, capsys, "setup", "--plan", "--format", "json", "--select", "mypy")
    section = json.loads(out)["sections"][0]
    assert section["text"] == '[tool.mypy]\nfiles = ["src"]\n'


# --- the project's own test command -------------------------------------------------------------


def _script_repo(repo, exit_code: int) -> None:
    repo.write("pyproject.toml", BARE)
    (repo.root / "tests" / "test_demo.py").write_text("import unittest\n")
    repo.write("tests/run.sh", f"echo ran the suite\nexit {exit_code}\n")


def test_tests_run_sh_replaces_unittest_discovery(repo, capsys) -> None:
    _script_repo(repo, 0)
    tests = categories(repo, capsys)["tests"]
    assert tests["coverage"] == "covered"
    assert [p["id"] for p in tests["providers"]] == ["test-command"]
    code, out = run(repo, capsys, "check", "tests", "--format", "json")
    (result,) = json.loads(out)["results"]
    assert (code, result["provider"], result["status"]) == (0, "test-command", "pass")
    assert result["command"][-1] == "tests/run.sh"


def test_a_failing_test_script_is_a_finding(repo, capsys) -> None:
    _script_repo(repo, 3)
    code, out = run(repo, capsys, "check", "tests", "--format", "json")
    (finding,) = json.loads(out)["results"][0]["findings"]
    assert code == 1
    assert "failed (exit 3)" in finding["message"] and "ran the suite" in finding["message"]


def test_configured_test_command_replaces_pytest(repo, capsys) -> None:
    repo.tool("pytest", exit_code=1)
    with (repo.root / "pyproject.toml").open("a") as fh:
        fh.write(f'\n[tool.pyrepnix.tests]\ncommand = ["{sys.executable}", "-c", "print(1)"]\n')
    _, out = run(repo, capsys, "check", "tests", "--format", "json")
    assert [(r["provider"], r["status"]) for r in json.loads(out)["results"]] == [("test-command", "pass")]
    pytest_status = next(p for p in categories(repo, capsys)["tests"]["providers"] if p["id"] == "pytest")
    assert "replaced by [tool.pyrepnix.tests] command" in pytest_status["evidence"]


def test_tests_get_a_longer_timeout() -> None:
    assert parse_config({}).tests_timeout_seconds == 1800
    assert parse_config({"execution": {"timeout-seconds": 3600}}).tests_timeout_seconds == 3600
    config = parse_config({"tests": {"command": "bash tests/run.sh", "timeout-seconds": 60}})
    assert (config.test_command, config.tests_timeout_seconds) == (["bash", "tests/run.sh"], 60)
    for bad in ({"command": []}, {"command": 3}, {"timeout-seconds": "x"}, {"cmd": "x"}):
        with pytest.raises(ConfigError):
            parse_config({"tests": bad})


# --- release readiness and package publishing ------------------------------------------------------


def test_docs_releases_md_is_a_changelog(repo, capsys) -> None:
    (repo.root / "CHANGELOG.md").unlink()
    repo.write("docs/releases.md", "# Releases\n")
    code, out = run(repo, capsys, "check", "release", "--format", "json")
    assert (code, json.loads(out)["results"][0]["findings"]) == (0, [])
    repo.write("plans/notes/changes.md", "")
    (repo.root / "docs" / "releases.md").unlink()
    assert run(repo, capsys, "check", "release")[0] == 1


TRUSTED = """
on: {push: {tags: ["v*"]}}
jobs:
  publish:
    runs-on: ubuntu-latest
    environment: pypi
    permissions:
      id-token: write  # trusted publishing
    steps:
      - uses: pypa/gh-action-pypi-publish@release/v1
"""


def test_trusted_publishing_counts_as_package_publishing(repo, capsys) -> None:
    assert categories(repo, capsys)["package-health"]["coverage"] == "missing"
    repo.write(".github/workflows/release.yml", TRUSTED)
    assert categories(repo, capsys)["package-health"]["coverage"] == "covered"
    code, out = run(repo, capsys, "check", "package-health", "--format", "json")
    assert (code, json.loads(out)["results"][0]["status"]) == (0, "pass")


@pytest.mark.parametrize(
    ("change", "kind"),
    [
        (lambda t: t.replace("id-token: write  # trusted publishing", "contents: read"), "missing-id-token"),
        (lambda t: t + "        with:\n          password: ${{ secrets.PYPI_TOKEN }}\n", "token-publishing"),
    ],
)
def test_publishing_without_trusted_publishing_is_reported(repo, capsys, change, kind) -> None:
    repo.write(".github/workflows/release.yml", change(TRUSTED))
    _, out = run(repo, capsys, "check", "package-health", "--format", "json")
    (finding,) = json.loads(out)["results"][0]["findings"]
    assert (finding["type"], finding["file"]) == (kind, ".github/workflows/release.yml")
