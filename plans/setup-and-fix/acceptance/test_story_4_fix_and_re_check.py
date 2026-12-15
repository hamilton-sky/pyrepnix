"""Story 4: Fix and re-check."""

from __future__ import annotations

import pytest
from setup_fix_support import fixer_calls

ALL_FIXERS = """
[dependency-groups]
dev = ["ruff", "isort", "black", "codespell"]

[tool.ruff.format]

[tool.isort]
profile = "black"

[tool.black]
line-length = 120
"""

EXPECTED_ORDER = [
    ("ruff", ["check", "--fix", "."]),
    ("isort", ["."]),
    ("ruff", ["format", "."]),
    ("black", ["."]),
    ("codespell", ["-w"]),
]

INACTIVE = """
[dependency-groups]
dev = ["ruff"]

[tool.ruff.format]

[tool.pyrepnix.providers]
disable = ["codespell"]
"""

FORMAT_DIRTY = (["format", "--check"], 1, "Would reformat: src/demo/__init__.py\n", "", 0)


@pytest.fixture
def fix_repo(make_repo):
    """A repository where ruff, isort, the Ruff formatter, Black and codespell are all active, with fake tools."""
    repo = make_repo("uv", extra=ALL_FIXERS)
    repo.tool("ruff", default=(0, "[]", "", 0))
    for name in ("isort", "black", "codespell"):
        repo.tool(name)
    return repo


def recheck_calls(repo):
    fixers = set(map(lambda c: (c[0], tuple(c[1])), EXPECTED_ORDER))
    return [c for c in repo.calls() if (c["tool"], tuple(c["argv"])) not in fixers]


# - [ ] `pyrepnix fix` runs the fixer of every active provider that has one, one at a time, in this order: Ruff
#   `check --fix .`, isort `.`, Ruff formatter `format .`, Black `.`, codespell `-w`. It prints one line per fixer.
def test_fix_runs_every_active_fixer_in_order(cli, fix_repo):
    result = cli(fix_repo.root, "fix")
    assert result.code == 0, result.text
    assert fixer_calls(fix_repo) == EXPECTED_ORDER


def test_fix_prints_one_line_per_fixer(cli, fix_repo):
    result = cli(fix_repo.root, "fix", "--no-check")
    assert result.code == 0, result.text
    lines = [line.lower() for line in result.text.splitlines() if line.strip()]
    for name in ("isort", "black", "codespell"):
        assert len([line for line in lines if name in line]) == 1, result.text
    assert len([line for line in lines if "ruff" in line]) == 2, result.text


# - [ ] It then runs `check` for the categories of the fixers that ran (one report, as `check` prints it) and exits
#   with check's exit code.
def test_fix_rechecks_after_the_fixers_and_exits_0_when_check_is_clean(cli, fix_repo):
    result = cli(fix_repo.root, "fix")
    assert result.code == 0, result.text
    calls = fix_repo.calls()
    last_fixer = max(i for i, c in enumerate(calls) if (c["tool"], c["argv"]) in [(t, a) for t, a in EXPECTED_ORDER])
    after = calls[last_fixer + 1 :]
    assert {c["tool"] for c in after} == {"ruff", "isort", "black", "codespell"}
    assert ["format", "--check", "."] in [c["argv"] for c in after]
    assert ["--check", "."] in [c["argv"] for c in after if c["tool"] == "black"]


def test_fix_exits_with_the_exit_code_of_check_when_findings_remain(cli, make_repo):
    repo = make_repo("uv", extra=ALL_FIXERS)
    repo.tool("ruff", default=(0, "[]", "", 0), rules=[FORMAT_DIRTY])
    for name in ("isort", "black", "codespell"):
        repo.tool(name)
    check = cli(repo.root, "check")
    assert check.code == 1, check.text
    result = cli(repo.root, "fix")
    assert result.code == 1


# - [ ] `pyrepnix fix <category>` runs only the fixers of that category and re-checks only it.
def test_fix_lint_runs_only_the_lint_fixer_and_rechecks_only_lint(cli, fix_repo):
    result = cli(fix_repo.root, "fix", "lint")
    assert result.code == 0, result.text
    assert fixer_calls(fix_repo) == [("ruff", ["check", "--fix", "."])]
    assert fix_repo.calls("isort") == []
    assert fix_repo.calls("black") == []
    assert fix_repo.calls("codespell") == []
    assert all(c["argv"][0] != "format" for c in fix_repo.calls("ruff"))
    assert [c for c in recheck_calls(fix_repo) if c["tool"] == "ruff"]


def test_fix_format_runs_the_format_fixers_in_order_and_rechecks_only_format(cli, fix_repo):
    result = cli(fix_repo.root, "fix", "format")
    assert result.code == 0, result.text
    assert fixer_calls(fix_repo) == [("isort", ["."]), ("ruff", ["format", "."]), ("black", ["."])]
    assert fix_repo.calls("codespell") == []
    assert all(c["argv"][0] != "check" for c in fix_repo.calls("ruff"))
    assert [c for c in recheck_calls(fix_repo) if c["tool"] == "black"]


# - [ ] A category with no active fixer prints `Nothing to fix.` and exits 0.
@pytest.mark.parametrize("category", ["types", "tests", "security"])
def test_a_category_with_no_active_fixer_prints_nothing_to_fix(cli, fix_repo, category):
    result = cli(fix_repo.root, "fix", category)
    assert result.code == 0, result.text
    assert "Nothing to fix." in result.text
    assert fix_repo.calls() == []


# - [ ] `--no-check` skips the re-check and exits 0 when every fixer ran.
def test_no_check_skips_the_recheck_and_exits_0(cli, make_repo):
    repo = make_repo("uv", extra=ALL_FIXERS)
    repo.tool("ruff", default=(0, "[]", "", 0), rules=[FORMAT_DIRTY])
    for name in ("isort", "black", "codespell"):
        repo.tool(name)
    result = cli(repo.root, "fix", "--no-check")
    assert result.code == 0, result.text
    assert fixer_calls(repo) == EXPECTED_ORDER
    assert recheck_calls(repo) == []


# - [ ] A fixer that cannot start, times out, or exits with a code outside its accepted codes (Ruff check: 0 or 1;
#   codespell: 0 or 65; the others: 0) is reported and makes the exit code 2.
@pytest.mark.parametrize(
    ("tool", "argv", "code", "expected"),
    [
        ("ruff", ["check", "--fix"], 1, 0),
        ("ruff", ["check", "--fix"], 2, 2),
        ("ruff", ["format"], 1, 2),
        ("isort", [], 1, 2),
        ("black", [], 1, 2),
        ("codespell", ["-w"], 65, 0),
        ("codespell", ["-w"], 1, 2),
        ("codespell", ["-w"], 2, 2),
    ],
)
def test_fixer_exit_codes(cli, make_repo, tool, argv, code, expected):
    repo = make_repo("uv", extra=ALL_FIXERS)
    repo.tool("ruff", default=(0, "[]", "", 0))
    for name in ("isort", "black", "codespell"):
        repo.tool(name)
    repo.tool(
        tool, default=(0, "[]" if tool == "ruff" else "", "", 0), rules=[(argv, code, "", f"{tool} said {code}\n", 0)]
    )
    result = cli(repo.root, "fix", "--no-check")
    assert result.code == expected, result.text
    if expected == 2:
        assert tool in result.text.lower()
        assert str(code) in result.text


def test_a_failing_fixer_makes_the_exit_code_2_even_with_the_recheck(cli, fix_repo):
    fix_repo.tool("black", default=(1, "", "black broke\n", 0))
    result = cli(fix_repo.root, "fix")
    assert result.code == 2, result.text
    assert "black" in result.text.lower()


def test_a_fixer_that_cannot_start_is_reported_and_exits_2(cli, make_repo):
    repo = make_repo("uv", extra=ALL_FIXERS)
    repo.tool("ruff", default=(0, "[]", "", 0))
    for name in ("black", "codespell"):
        repo.tool(name)
    repo.tool("isort", interpreter="/nonexistent/python")
    result = cli(repo.root, "fix", "--no-check")
    assert result.code == 2, result.text
    assert "isort" in result.text.lower()


def test_a_fixer_that_times_out_is_reported_and_exits_2(cli, make_repo):
    repo = make_repo("uv", extra=ALL_FIXERS + "\n[tool.pyrepnix.execution]\ntimeout-seconds = 1\n")
    repo.tool("ruff", default=(0, "[]", "", 0))
    for name in ("black", "codespell"):
        repo.tool(name)
    repo.tool("isort", default=(0, "", "", 30))
    result = cli(repo.root, "fix", "--no-check")
    assert result.code == 2, result.text
    assert "isort" in result.text.lower()


# - [ ] Inactive providers (not installed, not configured, disabled, or their category `off`) are never run.
def test_inactive_providers_are_never_run(cli, make_repo):
    repo = make_repo(
        "uv",
        extra=INACTIVE,
    )
    repo.tool("ruff", default=(0, "[]", "", 0))
    # Present in the virtual environment but neither declared, configured nor used: not configured.
    repo.tool("isort")
    repo.tool("black")
    # Installed and zero-config, but disabled in the pyrepnix configuration.
    repo.tool("codespell")
    result = cli(repo.root, "fix")
    assert result.code == 0, result.text
    assert fixer_calls(repo) == [("ruff", ["check", "--fix", "."]), ("ruff", ["format", "."])]
    assert repo.calls("isort") == []
    assert repo.calls("black") == []
    assert repo.calls("codespell") == []


def test_a_provider_whose_category_is_off_is_never_run(cli, make_repo):
    repo = make_repo("uv", extra=ALL_FIXERS + '\n[tool.pyrepnix.categories]\nlint = "off"\n')
    repo.tool("ruff", default=(0, "[]", "", 0))
    for name in ("isort", "black", "codespell"):
        repo.tool(name)
    result = cli(repo.root, "fix")
    assert result.code == 0, result.text
    assert ("ruff", ["check", "--fix", "."]) not in fixer_calls(repo)
    assert fixer_calls(repo) == [
        ("isort", ["."]),
        ("ruff", ["format", "."]),
        ("black", ["."]),
        ("codespell", ["-w"]),
    ]


# Edge case: `fix` in a repository that is not Python exits 2 like `check`.
def test_fix_in_a_directory_that_is_not_a_python_repository_exits_2(cli, not_a_python_repo):
    result = cli(not_a_python_repo, "fix")
    assert result.code == 2
    assert "no Python project" in result.err
