from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

from pyrepnix.cli import main

PYPROJECT = """
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "demo"
version = "1.0.0"
description = "Demo"
readme = "README.md"
license = "MIT"
dependencies = ["requests>=2"]

[dependency-groups]
dev = ["ruff", "isort", "black", "codespell"]

[tool.ruff.format]

[tool.isort]
profile = "black"

[tool.black]
line-length = 120
"""

FIXERS = [
    ("ruff", ["check", "--fix", "."]),
    ("isort", ["."]),
    ("ruff", ["format", "."]),
    ("black", ["."]),
    ("codespell", ["-w"]),
]


def fake(repo, name: str, codes: dict[str, int] | None = None) -> None:
    """A fake tool that logs its argv and exits with the code mapped to its first argument (default 0)."""
    log = repo.root / ".venv" / "argv.log"
    script = repo.root / ".venv" / "bin" / name
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"with open({str(log)!r}, 'a') as f:\n"
        f"    f.write(json.dumps([{name!r}, sys.argv[1:]]) + '\\n')\n"
        f"sys.stdout.write({'[]' if name == 'ruff' else ''!r})\n"
        f"sys.exit({codes or {}!r}.get(sys.argv[1] if len(sys.argv) > 1 else '', 0))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)


def calls(repo) -> list[tuple[str, list[str]]]:
    log = repo.root / ".venv" / "argv.log"
    if not log.exists():
        return []
    return [(n, a) for n, a in map(json.loads, log.read_text().splitlines())]


def fixer_calls(repo) -> list[tuple[str, list[str]]]:
    return [c for c in calls(repo) if c in FIXERS]


def setup(repo, codes: dict[str, dict[str, int]] | None = None) -> None:
    repo.write("pyproject.toml", PYPROJECT)
    for name in ("ruff", "isort", "black", "codespell"):
        fake(repo, name, (codes or {}).get(name))


def run(repo, capsys, *args: str) -> tuple[int, str]:
    code = main(["--no-color", "-C", str(repo.root), *args])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_fixers_run_in_order_with_their_arguments(repo, capsys) -> None:
    setup(repo)
    code, out = run(repo, capsys, "fix", "--no-check")
    assert code == 0, out
    assert fixer_calls(repo) == FIXERS
    assert calls(repo) == FIXERS
    lines = [line.lower() for line in out.splitlines() if line.strip()]
    assert len([line for line in lines if "isort" in line]) == 1


def test_fix_lint_runs_only_the_ruff_fixer(repo, capsys) -> None:
    setup(repo)
    code, out = run(repo, capsys, "fix", "lint")
    assert code == 0, out
    assert fixer_calls(repo) == [("ruff", ["check", "--fix", "."])]
    assert all(c[0] == "ruff" for c in calls(repo))
    assert ("ruff", ["format", "--check", "."]) not in calls(repo)


def test_recheck_runs_after_the_fixers_and_only_for_their_categories(repo, capsys) -> None:
    setup(repo)
    code, out = run(repo, capsys, "fix", "format")
    assert code == 0, out
    seen = calls(repo)
    assert fixer_calls(repo) == [("isort", ["."]), ("ruff", ["format", "."]), ("black", ["."])]
    assert ("black", ["--check", "."]) in seen
    assert not any(c[0] == "codespell" for c in seen)
    assert not any(c == ("ruff", ["check", "--fix", "."]) for c in seen)


def test_inactive_providers_are_not_run(repo, capsys) -> None:
    repo.write("pyproject.toml", PYPROJECT.replace('"isort", "black", "codespell"', ""))
    for name in ("ruff", "isort", "black", "codespell"):
        fake(repo, name)
    code, out = run(repo, capsys, "fix", "--no-check")
    assert code == 0, out
    assert fixer_calls(repo) == [("ruff", ["check", "--fix", "."]), ("ruff", ["format", "."])]


def test_no_check_skips_the_recheck(repo, capsys) -> None:
    setup(repo)
    code, _ = run(repo, capsys, "fix", "--no-check")
    assert code == 0
    assert calls(repo) == FIXERS


def test_nothing_to_fix_for_a_category_without_fixers(repo, capsys) -> None:
    setup(repo)
    code, out = run(repo, capsys, "fix", "types")
    assert code == 0
    assert "Nothing to fix." in out
    assert calls(repo) == []


def test_fixer_exit_codes(repo, capsys) -> None:
    for name, codes, expected in [
        ("ruff", {"check": 1}, 0),
        ("ruff", {"check": 2}, 2),
        ("ruff", {"format": 1}, 2),
        ("isort", {".": 1}, 2),
        ("black", {".": 1}, 2),
        ("codespell", {"-w": 65}, 0),
        ("codespell", {"-w": 1}, 2),
    ]:
        setup(repo, {name: codes})
        code, out = run(repo, capsys, "fix", "--no-check")
        assert code == expected, (name, codes, out)
        if expected == 2:
            assert name in out.lower()
            assert str(next(iter(codes.values()))) in out


def test_exit_code_is_the_check_exit_code(repo, capsys) -> None:
    setup(repo, {"black": {"--check": 1}})
    code_check, _ = run(repo, capsys, "check")
    code, _ = run(repo, capsys, "fix")
    assert code == code_check == 1


def test_a_failing_fixer_wins_over_a_clean_recheck(repo, capsys) -> None:
    setup(repo, {"isort": {".": 3}})
    code, out = run(repo, capsys, "fix")
    assert code == 2
    assert "isort" in out.lower()


def test_check_still_runs_every_category_without_and_with_a_filter(repo, capsys) -> None:
    from pyrepnix.check import plan_tasks
    from pyrepnix.config.settings import load_config
    from pyrepnix.repository.detect import detect_repository

    setup(repo)
    ctx = detect_repository(repo.root)
    config = load_config(repo.root, ctx.pyproject)
    everything = {t.id for t in plan_tasks(ctx, config)[0]}
    assert {"ruff", "ruff-format", "black", "isort", "codespell"} <= everything
    assert {t.id for t in plan_tasks(ctx, config, None)[0]} == everything
    assert {t.id for t in plan_tasks(ctx, config, "format")[0]} == {"ruff-format", "black", "isort"}
    assert {t.id for t in plan_tasks(ctx, config, {"format"})[0]} == {"ruff-format", "black", "isort"}
    assert {t.id for t in plan_tasks(ctx, config, ["lint", "documentation"])[0]} >= {"ruff", "codespell"}
    assert not {t.id for t in plan_tasks(ctx, config, {"lint", "documentation"})[0]} & {"black", "isort"}


def test_fix_help_lists_no_check(capsys) -> None:
    try:
        main(["fix", "--help"])
    except SystemExit as exit_:
        assert exit_.code == 0
    assert "--no-check" in capsys.readouterr().out
