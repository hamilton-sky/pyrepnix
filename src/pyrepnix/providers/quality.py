"""Type checking, linting, formatting, dead code, architecture and documentation providers."""

from __future__ import annotations

from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.execution import _exec, _failed_to_run, _with_report_file, simple
from pyrepnix.providers.targets import all_targets, ruff_targets, source_targets
from pyrepnix.repository.detect import RepositoryContext

RUFF_FORMAT_PATTERNS = (
    r"^Would reformat: (?P<file>.+)$",
    r"^(?P<file>[^\s:][^:\n]*):\d+:\d+: unformatted:",
    r"^\s*--> (?P<file>[^:\n]+):\d+:\d+",
)


def _mypy_args(ctx: RepositoryContext) -> list[str]:
    args = ["--no-color-output", "--show-column-numbers", "--no-error-summary", "--show-error-codes"]
    if "files" in (ctx.tool.get("mypy") or {}) or ctx.setup_cfg.has_option("mypy", "files"):
        return args
    return [*args, *all_targets(ctx)]


def _interrogate(inp: RunInput) -> Outcome:
    # With [tool.interrogate] the project's own settings apply; otherwise use a common default.
    result = _exec(inp, [] if "interrogate" in inp.ctx.tool else ["--quiet", "--fail-under", "80"])
    error = _failed_to_run(result, "interrogate")
    if error:
        return Outcome(error=error, commands=[result])
    if result.exit_code == 0:
        return Outcome(commands=[result])
    if result.exit_code == 1:
        return Outcome(
            findings=n.generic_failure(
                "interrogate", "documentation", result.output, "Docstring coverage is below the configured minimum."
            ),
            commands=[result],
        )
    return Outcome(
        error=f"interrogate exited with code {result.exit_code}.\n{result.output[-2000:]}", commands=[result]
    )


TYPE_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="mypy",
        name="mypy",
        category="types",
        packages=("mypy",),
        binary="mypy",
        description="Type-checks annotated Python code before it runs.",
        docs="https://mypy.readthedocs.io/",
        run=simple("mypy", _mypy_args, n.mypy),
        tool_sections=("mypy",),
        config_files=("mypy.ini", ".mypy.ini"),
        ini_sections=(("setup.cfg", "mypy"),),
        usage=r"(^|[\s/'\"])mypy([\s'\"]|$)",
        priority="baseline",
    ),
    Provider(
        id="pyright",
        name="Pyright",
        category="types",
        packages=("pyright", "basedpyright"),
        binary="pyright",
        description="Fast static type checker for Python.",
        docs="https://microsoft.github.io/pyright/",
        run=simple("Pyright", lambda ctx: ["--outputjson"], n.pyright),
        tool_sections=("pyright",),
        config_files=("pyrightconfig.json",),
        usage=r"(^|[\s/'\"])pyright([\s'\"]|$)",
    ),
)


LINT_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="ruff",
        name="Ruff",
        category="lint",
        packages=("ruff",),
        binary="ruff",
        description="Finds bugs and risky or inconsistent code with hundreds of fast lint rules.",
        docs="https://docs.astral.sh/ruff/linter/",
        run=simple(
            "Ruff",
            lambda ctx: ["check", "--output-format", "json", "--no-fix", "--exit-zero", *ruff_targets(ctx)],
            n.ruff_check,
            changed_args=lambda ctx, paths: [
                "check",
                "--output-format",
                "json",
                "--no-fix",
                "--exit-zero",
                "--force-exclude",
                *paths,
            ],
        ),
        file_types=(".py", ".pyi"),
        fixer=("check", "--fix"),
        fix_targets=ruff_targets,
        fixer_ok=(0, 1),
        tool_sections=("ruff",),
        config_files=("ruff.toml", ".ruff.toml"),
        usage=r"ruff(\s+check|-pre-commit|\s*$|['\"]?\s*\n)|id:\s*ruff\b",
        zero_config=True,
        priority="baseline",
    ),
    Provider(
        id="flake8",
        name="Flake8",
        category="lint",
        packages=("flake8",),
        binary="flake8",
        description="Checks style and common errors with pycodestyle and pyflakes.",
        docs="https://flake8.pycqa.org/",
        run=simple("Flake8", lambda ctx: ["--exit-zero", "."], n.flake8),
        config_files=(".flake8",),
        ini_sections=(("setup.cfg", "flake8"), ("tox.ini", "flake8")),
        usage=r"(^|[\s/'\"])flake8([\s'\"]|$)",
    ),
    Provider(
        id="pylint",
        name="Pylint",
        category="lint",
        extra_categories=("duplication",),
        packages=("pylint",),
        binary="pylint",
        description="Deep static analysis, including duplicate-code detection.",
        docs="https://pylint.readthedocs.io/",
        run=simple("Pylint", lambda ctx: ["--output-format=json", "--exit-zero", *all_targets(ctx)], n.pylint),
        tool_sections=("pylint",),
        config_files=(".pylintrc", "pylintrc"),
        usage=r"(^|[\s/'\"])pylint([\s'\"]|$)",
        priority="advanced",
    ),
)


FORMAT_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="ruff-format",
        name="Ruff formatter",
        category="format",
        packages=("ruff",),
        binary="ruff",
        description="Formats Python code consistently (Black-compatible).",
        docs="https://docs.astral.sh/ruff/formatter/",
        run=simple(
            "Ruff formatter",
            lambda ctx: ["format", "--check", "."],
            lambda out, root: n.reformat_lines("ruff-format", out, RUFF_FORMAT_PATTERNS, root, "ruff format"),
            changed_args=lambda ctx, paths: ["format", "--check", "--force-exclude", *paths],
        ),
        file_types=(".py", ".pyi"),
        fixer=("format", "."),
        tool_sections=("ruff.format",),
        usage=r"ruff\s+format|id:\s*ruff-format\b",
        priority="baseline",
    ),
    Provider(
        id="black",
        name="Black",
        category="format",
        packages=("black",),
        binary="black",
        description="The uncompromising Python code formatter.",
        docs="https://black.readthedocs.io/",
        run=simple(
            "Black",
            lambda ctx: ["--check", "."],
            lambda out, root: n.reformat_lines("black", out, r"^would reformat (?P<file>.+)$", root, "black ."),
            stream="stderr",
            changed_args=lambda ctx, paths: ["--check", *paths],
        ),
        file_types=(".py", ".pyi"),
        fixer=(".",),
        tool_sections=("black",),
        usage=r"(^|[\s/'\"])black([\s'\"]|$)|id:\s*black\b",
    ),
    Provider(
        id="isort",
        name="isort",
        category="format",
        packages=("isort",),
        binary="isort",
        description="Sorts imports consistently.",
        docs="https://pycqa.github.io/isort/",
        run=simple(
            "isort",
            lambda ctx: ["--check-only", "."],
            lambda out, root: n.reformat_lines(
                "isort", out, r"^ERROR: (?P<file>.+?) Imports are incorrectly sorted", root, "isort ."
            ),
            stream="both",
            changed_args=lambda ctx, paths: ["--check-only", "--filter-files", *paths],
        ),
        file_types=(".py", ".pyi"),
        fixer=(".",),
        tool_sections=("isort",),
        config_files=(".isort.cfg",),
        ini_sections=(("setup.cfg", "isort"), ("tox.ini", "isort")),
        usage=r"(^|[\s/'\"])isort([\s'\"]|$)",
    ),
)


DEAD_CODE_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="vulture",
        name="Vulture",
        category="dead-code",
        packages=("vulture",),
        binary="vulture",
        description="Finds unused functions, classes, variables, and imports.",
        docs="https://github.com/jendrikseipp/vulture",
        run=simple(
            "Vulture", lambda ctx: [] if "vulture" in ctx.tool else source_targets(ctx), n.vulture, finding_codes=(1, 3)
        ),
        tool_sections=("vulture",),
        usage=r"(^|[\s/'\"])vulture([\s'\"]|$)",
        zero_config=True,
    ),
    Provider(
        id="deptry",
        name="deptry",
        category="dead-code",
        packages=("deptry",),
        binary="deptry",
        description="Finds unused, missing, and misplaced dependencies.",
        docs="https://deptry.com/",
        run=_with_report_file("deptry", lambda inp, report: [".", "--json-output", str(report)], n.deptry),
        tool_sections=("deptry",),
        usage=r"(^|[\s/'\"])deptry([\s'\"]|$)",
        zero_config=True,
        applies=lambda ctx: ctx.has_file("pyproject.toml"),
    ),
)


ARCHITECTURE_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="import-linter",
        name="Import Linter",
        category="architecture",
        packages=("import-linter",),
        binary="lint-imports",
        description="Enforces rules about which modules may import which.",
        docs="https://import-linter.readthedocs.io/",
        run=simple("Import Linter", lambda ctx: ["--no-cache"], n.import_linter),
        tool_sections=("importlinter",),
        config_files=(".importlinter",),
        ini_sections=(("setup.cfg", "importlinter"),),
        priority="advanced",
    ),
)


DOCUMENTATION_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="codespell",
        name="codespell",
        category="documentation",
        packages=("codespell",),
        binary="codespell",
        description="Finds common misspellings in code and docs.",
        docs="https://github.com/codespell-project/codespell",
        run=simple(
            "codespell",
            lambda ctx: [],
            n.codespell,
            finding_codes=(1, 65),
            stream="both",
            changed_args=lambda ctx, paths: list(paths),
        ),
        file_types=("*",),
        fixer=("-w",),
        fixer_ok=(0, 65),
        tool_sections=("codespell",),
        config_files=(".codespellrc",),
        ini_sections=(("setup.cfg", "codespell"),),
        usage=r"codespell",
        zero_config=True,
    ),
    Provider(
        id="interrogate",
        name="interrogate",
        category="documentation",
        packages=("interrogate",),
        binary="interrogate",
        description="Checks docstring coverage against a minimum.",
        docs="https://interrogate.readthedocs.io/",
        run=lambda inp: _interrogate(inp),
        tool_sections=("interrogate",),
        usage=r"interrogate",
        priority="advanced",
    ),
)
