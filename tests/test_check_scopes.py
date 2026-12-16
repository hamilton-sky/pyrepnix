from __future__ import annotations

import json
import stat
import sys

from pyrepnix.cli import main
from pyrepnix.core.models import Finding

PYPROJECT = """
[project]
name = "demo"
version = "1"

[dependency-groups]
dev = ["ruff", "pytest"]

[tool.uv.workspace]
members = ["packages/*"]
"""

TEST = "def test_x():\n    assert True\n"


def fake(repo, name: str, body: str) -> None:
    """A fake tool that logs [name, argv, cwd] to a file, then runs `body` (it sees `cwd` and `argv`)."""
    log = repo.root / ".venv" / "calls.log"
    script = repo.root / ".venv" / "bin" / name
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "cwd, argv = os.getcwd(), sys.argv[1:]\n"
        f"with open({str(log)!r}, 'a') as f:\n"
        f"    f.write(json.dumps([{name!r}, argv, cwd]) + '\\n')\n" + body,
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


def calls(repo, name: str) -> list[tuple[list[str], str]]:
    log = repo.root / ".venv" / "calls.log"
    rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return [(argv, cwd) for n, argv, cwd in rows if n == name]


def workspace(repo, config: str = "", a_fails: bool = True, ruff: bool = True) -> None:
    repo.write("pyproject.toml", PYPROJECT + config)
    repo.write("src/demo/__init__.py", "")
    repo.write("tests/test_root.py", TEST)
    for member in ("a", "b"):
        repo.write(f"packages/{member}/pyproject.toml", f'[project]\nname = "pkg-{member}"\nversion = "1"\n')
        repo.write(f"packages/{member}/tests/test_{member}.py", TEST)
    fake(
        repo,
        "pytest",
        "if " + ("cwd.endswith('packages/a')" if a_fails else "False") + ":\n"
        "    print('FAILED tests/test_a.py::test_x - assert 0')\n"
        "    sys.exit(1)\n",
    )
    root = repo.root
    items = [
        {"code": "E1", "message": "m", "filename": f"{root}/packages/b/src/b.py", "location": {"row": 1, "column": 1}},
        {"code": "E2", "message": "m", "filename": f"{root}/src/demo/__init__.py", "location": {"row": 1, "column": 1}},
    ]
    fake(
        repo,
        "ruff",
        "if argv[:1] == ['check']:\n" + (f"    print({json.dumps(items)!r})\n" if ruff else "    print('[]')\n"),
    )


def check(repo, capsys, *args: str) -> tuple[int, dict]:
    code = main(["--no-color", "-C", str(repo.root), "check", "--format", "json", *args])
    return code, json.loads(capsys.readouterr().out)


def test_pytest_runs_once_per_scope_with_tests(repo, capsys) -> None:
    workspace(repo)
    check(repo, capsys)
    root = str(repo.root)
    runs = {cwd: argv for argv, cwd in calls(repo, "pytest")}
    assert sorted(runs) == [root, f"{root}/packages/a", f"{root}/packages/b"]
    assert "--ignore=packages/a" in runs[root] and "--ignore=packages/b" in runs[root]
    assert not [a for a in runs[f"{root}/packages/a"] if a.startswith("--ignore")]


def test_member_failure_is_attributed_to_its_scope(repo, capsys) -> None:
    workspace(repo)
    code, data = check(repo, capsys)
    assert code == 1
    tests = [f for r in data["results"] for f in r["findings"] if f["category"] == "tests"]
    assert [(f["scope"], f["file"]) for f in tests] == [("packages/a", "packages/a/tests/test_a.py")]
    assert {r["provider"] for r in data["results"] if r["category"] == "tests"} == {"pytest"}
    assert {r.get("scope") for r in data["results"] if r["category"] == "tests"} == {".", "packages/a", "packages/b"}


def test_ruff_findings_get_scope_of_their_file(repo, capsys) -> None:
    workspace(repo)
    _, data = check(repo, capsys)
    lint = {f["file"]: f["scope"] for r in data["results"] for f in r["findings"] if f["category"] == "lint"}
    assert lint == {"packages/b/src/b.py": "packages/b", "src/demo/__init__.py": "."}


def test_scoped_fingerprint_differs_from_unscoped() -> None:
    def make(scope: str | None) -> Finding:
        return Finding("ruff", "lint", "lint-violation", "warning", "m", file="packages/a/x.py", scope=scope)

    assert make("packages/a").fingerprint != make(None).fingerprint


def test_scope_with_tests_off_loses_task_and_findings(repo, capsys) -> None:
    workspace(repo, '\n[tool.pyrepnix.scopes."packages/a".categories]\ntests = "off"\n')
    _, data = check(repo, capsys)
    assert not [f for r in data["results"] for f in r["findings"] if f["category"] == "tests"]
    assert str(repo.root / "packages" / "a") not in [cwd for _, cwd in calls(repo, "pytest")]


def test_required_tests_on_scope_without_tests_exits_2(repo, capsys) -> None:
    workspace(repo, '\n[tool.pyrepnix.scopes."packages/x".categories]\ntests = "required"\n')
    repo.write("packages/x/pyproject.toml", '[project]\nname = "pkg-x"\nversion = "1"\n')
    code, data = check(repo, capsys)
    assert code == 2
    assert "tests@packages/x" in data["summary"]["missingRequired"]


def test_repo_wide_off_with_scope_optional_keeps_only_that_scope(repo, capsys) -> None:
    workspace(
        repo,
        '\n[tool.pyrepnix.categories]\nlint = "off"\n'
        '[tool.pyrepnix.scopes."packages/b".categories]\nlint = "optional"\n',
    )
    _, data = check(repo, capsys)
    assert calls(repo, "ruff")
    lint = [f["file"] for r in data["results"] for f in r["findings"] if f["category"] == "lint"]
    assert lint == ["packages/b/src/b.py"]


def test_single_package_has_no_scope_key(repo, capsys) -> None:
    fake(repo, "pytest", "print('FAILED tests/test_demo.py::test_ok - x')\nsys.exit(1)\n")
    fake(repo, "ruff", "print('[]')\n")
    code, data = check(repo, capsys)
    assert code == 1
    assert "scope" not in json.dumps(data)


def test_required_tests_need_an_eligible_workspace_scope(repo, capsys) -> None:
    repo.write("pyproject.toml", PYPROJECT + '\n[tool.pyrepnix.categories]\ntests = "required"\n')
    repo.write("packages/a/pyproject.toml", "")
    (repo.root / "tests/test_demo.py").unlink()
    repo.tool("pytest")
    code, data = check(repo, capsys, "tests")
    assert code == 2 and data["summary"]["missingRequired"] == ["tests"]

    repo.write("packages/a/tests/test_a.py", TEST)
    from pyrepnix.check import plan_tasks
    from pyrepnix.config.settings import Config
    from pyrepnix.repository.detect import detect_repository

    tasks, missing = plan_tasks(detect_repository(repo.root), Config(category_modes={"tests": "required"}), "tests", [])
    assert not tasks and not missing


def test_pylint_respects_category_selection_and_modes(repo, capsys) -> None:
    repo.write("pyproject.toml", "[tool.pylint]\n")
    repo.tool("pylint", stdout=json.dumps([{"symbol": "unused-import"}, {"symbol": "duplicate-code"}]))
    for category in ("lint", "duplication"):
        code, report = check(repo, capsys, category)
        [result] = report["results"]
        assert code == 1 and result["category"] == category
        assert [f["category"] for f in result["findings"]] == [category]
    repo.write("pyrepnix.toml", '[categories]\nlint = "off"\nduplication = "required"\n')
    code, report = check(repo, capsys)
    assert code == 1 and report["results"][0]["category"] == "duplication"
    assert check(repo, capsys, "lint")[1]["results"] == []
