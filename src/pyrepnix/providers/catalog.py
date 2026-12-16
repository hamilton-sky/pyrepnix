"""The built-in provider catalog: which Python tools pyrepnix knows and how to run them."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path

from pyrepnix.config.settings import Config
from pyrepnix.core.models import Finding
from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Outcome, Provider, RunInput, usage_text
from pyrepnix.providers.reports import read_counts, report_stamp
from pyrepnix.providers.targets import all_targets, ruff_targets, source_targets
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.runners.command import CommandResult, run_command

Parser = Callable[[str, str], list[Finding]]


def _exec(inp: RunInput, extra: list[str]) -> CommandResult:
    return run_command([*inp.command, *extra], inp.cwd, inp.timeout)


TESTS_TIMEOUT_KEY = "[tool.pyrepnix.tests] timeout-seconds"


def _failed_to_run(result: CommandResult, name: str, knob: str = "execution.timeout-seconds") -> str | None:
    if result.spawn_error:
        return f"{name} could not start: {result.spawn_error}"
    if result.timed_out:
        seconds = int(result.duration_ms / 1000)
        return f"{name} timed out after {seconds}s. Raise {knob} if this is expected."
    return None


def simple(
    name: str,
    args: Callable[[RepositoryContext], list[str]],
    parse: Parser,
    *,
    finding_codes: tuple[int, ...] = (1,),
    stream: str = "stdout",
    changed_args: Callable[[RepositoryContext, list[str]], list[str]] | None = None,
) -> Callable[[RunInput], Outcome]:
    """A runner for tools that print their findings and exit non-zero when there are any.

    `changed_args` builds the arguments for explicit files when the run has `inp.paths`.
    """

    def runner(inp: RunInput) -> Outcome:
        if inp.paths is not None and changed_args is not None:
            result = _exec(inp, changed_args(inp.ctx, inp.paths))
        else:
            result = _exec(inp, args(inp.ctx))
        error = _failed_to_run(result, name)
        if error:
            return Outcome(error=error, commands=[result])
        text = {"stdout": result.stdout, "stderr": result.stderr}.get(stream, result.output)
        if result.exit_code == 0 or result.exit_code in finding_codes:
            # Tools such as Ruff use --exit-zero. Their report is the only signal of findings.
            try:
                findings = parse(text, str(inp.ctx.root))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                return Outcome(error=f"{name} output could not be read ({exc}).", commands=[result])
            if findings or result.exit_code == 0:
                return Outcome(findings=findings, commands=[result])
            return Outcome(
                findings=n.generic_failure(name.lower(), "lint", result.output, f"{name} reported problems."),
                commands=[result],
            )
        return Outcome(error=f"{name} exited with code {result.exit_code}.\n{result.output[-2000:]}", commands=[result])

    return runner


def _with_report_file(
    name: str, build: Callable[[RunInput, Path], list[str]], parse: Parser
) -> Callable[[RunInput], Outcome]:
    """For tools that write their JSON report to a file instead of stdout."""

    def runner(inp: RunInput) -> Outcome:
        report = inp.tmp / f"{name.lower()}-report.json"
        result = _exec(inp, build(inp, report))
        error = _failed_to_run(result, name)
        if error:
            return Outcome(error=error, commands=[result])
        if result.exit_code not in (0, 1):
            return Outcome(
                error=f"{name} exited with code {result.exit_code}.\n{result.output[-2000:]}", commands=[result]
            )
        text = report.read_text(encoding="utf-8") if report.is_file() else "[]"
        try:
            findings = parse(text, str(inp.ctx.root))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return Outcome(error=f"{name} report could not be read ({exc}).", commands=[result])
        if result.exit_code == 1 and not findings:
            return Outcome(error=f"{name} exited with code 1 but produced no usable report.", commands=[result])
        return Outcome(findings=findings, commands=[result])

    return runner


# Ruff has printed "Would reformat: path" and, since 0.9, a diagnostic-style "--> path:line:col".
RUFF_FORMAT_PATTERNS = (
    r"^Would reformat: (?P<file>.+)$",
    r"^(?P<file>[^\s:][^:\n]*):\d+:\d+: unformatted:",
    r"^\s*--> (?P<file>[^:\n]+):\d+:\d+",
)


# --- providers with custom runners -----------------------------------------------------------


PYTEST_ARGS = ["-q", "-rfE", "--no-header", "-p", "no:cacheprovider", "--color=no"]


def _junit_args(inp: RunInput) -> list[str]:
    # Respect projects that already write a report or disable pytest's JUnit plugin.
    if "junit" in os.getenv("PYTEST_ADDOPTS", ""):
        return []
    for directory in {inp.ctx.root, inp.cwd}:
        for name in ("pytest.ini", ".pytest.ini", "setup.cfg", "tox.ini", "pyproject.toml", "pytest.toml"):
            with contextlib.suppress(OSError):
                if "junit" in (directory / name).read_text(encoding="utf-8", errors="replace"):
                    return []
    return [f"--junitxml={inp.tmp / 'pytest.xml'}"]


def _pytest(inp: RunInput) -> Outcome:
    ignores = []
    if inp.scope is not None:
        base = "" if inp.scope == "." else inp.scope + "/"
        ignores = [
            f"--ignore={s.path[len(base) :]}"
            for s in inp.ctx.scopes
            if s.path != inp.scope and s.path.startswith(base) and s.path != "."
        ]
    result = _exec(inp, [*PYTEST_ARGS, *ignores, *_junit_args(inp)])
    outcome = _pytest_outcome(result, inp.cwd, inp.tmp / "pytest.xml")
    for finding in outcome.findings:
        if inp.scope not in (None, ".") and finding.file and inp.ctx.has_file(f"{inp.scope}/{finding.file}"):
            finding.file = f"{inp.scope}/{finding.file}"
    return outcome


def _pytest_outcome(result: CommandResult, root: Path, report: Path) -> Outcome:
    outcome = _pytest_status(result, root)
    # Preserve pytest's native status if a plugin suppresses or changes the optional report.
    with contextlib.suppress(OSError, ValueError, RecursionError):
        outcome.test_counts = read_counts(report)
    return outcome


def _pytest_status(result: CommandResult, root: Path) -> Outcome:
    error = _failed_to_run(result, "pytest", TESTS_TIMEOUT_KEY)
    if error:
        return Outcome(error=error, commands=[result])
    if result.exit_code == 0:
        return Outcome(commands=[result])
    if result.exit_code == 5:
        return Outcome(warning="pytest collected no tests.", commands=[result])
    if result.exit_code == 1:
        findings = n.pytest(result.stdout, str(root)) or n.generic_failure(
            "pytest", "tests", result.output, "pytest reported failing tests."
        )
        for finding in findings:
            finding.category = "tests"
        return Outcome(findings=findings, commands=[result])
    return Outcome(error=f"pytest exited with code {result.exit_code}.\n{result.output[-2000:]}", commands=[result])


def _coverage_run(inp: RunInput, *, with_tests: bool = False) -> tuple[CommandResult, dict[str, str]]:
    env = {"COVERAGE_FILE": str(inp.tmp / ".coverage")}
    args = [*inp.command, "run", "-m", "pytest", *PYTEST_ARGS]
    if with_tests:
        args.extend(_junit_args(inp))
    run = run_command(args, inp.ctx.root, inp.timeout, env)
    return run, env


def _coverage(inp: RunInput) -> Outcome:
    run, env = _coverage_run(inp)
    return _coverage_report(inp, run, env)


def coverage_with_tests(inp: RunInput) -> tuple[Outcome, Outcome]:
    """Run the suite once under coverage and read both results from it: (tests, coverage).

    pytest and coverage.py would otherwise each run the whole suite, doubling `check` on a slow one.
    """
    run, env = _coverage_run(inp, with_tests=True)
    tests = _pytest_outcome(run, inp.ctx.root, inp.tmp / "pytest.xml")
    if tests.error and run.spawn_error:
        tests.error = tests.error.replace("pytest could not start", "coverage could not start")
    return tests, _coverage_report(inp, run, env)


def _coverage_report(inp: RunInput, run: CommandResult, env: dict[str, str]) -> Outcome:
    error = _failed_to_run(run, "coverage", TESTS_TIMEOUT_KEY)
    if error:
        return Outcome(error=error, commands=[run])
    if run.exit_code not in (0, 1):
        return Outcome(error=f"coverage run exited with code {run.exit_code}.\n{run.output[-2000:]}", commands=[run])
    report = run_command([*inp.command, "report", "--format=total"], inp.ctx.root, inp.timeout, env)
    if report.exit_code not in (0, 2):
        return Outcome(error=f"coverage report failed.\n{report.output[-2000:]}", commands=[run, report])
    # `--format=total` prints the number first; a fail_under message may follow on stdout.
    match = re.search(r"^\s*(\d+(?:\.\d+)?)\s*$", report.stdout, re.MULTILINE)
    if match:
        total = float(match.group(1))
    else:
        return Outcome(error=f"coverage total could not be read: {report.output[-500:]}", commands=[run, report])
    minimum = inp.config.coverage_min
    if minimum is None:
        fail_under = (inp.ctx.tool.get("coverage", {}).get("report", {}) or {}).get("fail_under")
        minimum = float(fail_under) if isinstance(fail_under, (int, float)) else None
    findings = []
    # coverage.py also reads .coveragerc, setup.cfg and tox.ini. Exit 2 means its threshold failed.
    if (minimum is not None and total < minimum) or (report.exit_code == 2 and inp.config.coverage_min is None):
        if minimum is None and (native := re.search(r"fail-under=(\d+(?:\.\d+)?)", report.output)):
            minimum = float(native.group(1))
        required = f"the required {minimum:g}%" if minimum is not None else "the configured coverage threshold"
        findings.append(
            Finding(
                provider="coverage",
                category="coverage",
                type="coverage-below-threshold",
                severity="error",
                message=f"Line coverage is {total:.1f}%, below {required}.",
                rule_id="coverage/threshold",
                remediation="Add tests for uncovered code, or lower the threshold deliberately.",
            )
        )
    return Outcome(findings=findings, commands=[run, report])


# --- unittest (standard library) ---------------------------------------------------------------

UNITTEST_INVOCATION = re.compile(r"-m\s+unittest\b(?P<args>[^\n;&|)]*)")


def _uses_pytest(ctx: RepositoryContext) -> bool:
    return (
        ctx.declares("pytest")
        or "pytest" in ctx.tool
        or ctx.has_file("pytest.ini")
        or ctx.setup_cfg.has_section("tool:pytest")
        or ctx.tox_ini.has_section("pytest")
        or bool(re.search(r"\bpytest\b", usage_text(ctx)))
    )


def _imports_unittest(ctx: RepositoryContext, cfg: object = None) -> bool:
    for rel in ctx.test_files[:50]:
        try:
            head = (ctx.root / rel).read_text(encoding="utf-8", errors="replace")[:4000]
        except OSError:
            continue
        if re.search(r"^\s*(import unittest|from unittest\b)", head, re.MULTILINE):
            return True
    return False


def unittest_suites(ctx: RepositoryContext) -> list[list[str]]:
    """The `discover` arguments the project's automation uses, e.g. `-s tests/py`; one run per start dir."""
    suites: list[list[str]] = []
    for match in UNITTEST_INVOCATION.finditer(usage_text(ctx)):
        try:
            words = shlex.split(match.group("args"))
        except ValueError:
            words = match.group("args").split()
        if not words or words[0] != "discover":
            continue
        start, top, i = None, None, 1
        while i < len(words):
            word = words[i]
            if word in ("-s", "--start-directory", "-t", "--top-level-directory") and i + 1 < len(words):
                if word in ("-s", "--start-directory"):
                    start = words[i + 1]
                else:
                    top = words[i + 1]
                i += 2
                continue
            if word in ("-p", "--pattern", "-k") and i + 1 < len(words):
                i += 2  # a pattern narrows the run to some tests; pyrepnix runs them all
                continue
            if not word.startswith("-") and start is None:
                start = word
            i += 1
        if start is None or not (ctx.root / start).is_dir():
            continue
        args = ["-s", start, *(["-t", top] if top else [])]
        if args not in suites:
            suites.append(args)
    return suites or [[]]


def _python(ctx: RepositoryContext) -> str:
    for name in ("python", "python3"):
        if ctx.venv_bin is not None:
            for candidate in (name, f"{name}.exe"):
                if (ctx.venv_bin / candidate).is_file():
                    return str(ctx.venv_bin / candidate)
    return shutil.which("python3") or shutil.which("python") or sys.executable


def _unittest(inp: RunInput) -> Outcome:
    findings: list[Finding] = []
    commands: list[CommandResult] = []
    warning = None
    for suite in unittest_suites(inp.ctx):
        result = run_command([_python(inp.ctx), "-m", "unittest", "discover", *suite], inp.ctx.root, inp.timeout)
        commands.append(result)
        error = _failed_to_run(result, "unittest", TESTS_TIMEOUT_KEY)
        if error:
            if result.timed_out:
                error += " If the project runs its tests another way, set [tool.pyrepnix.tests] command instead."
            return Outcome(error=error, findings=findings, commands=commands)
        if result.exit_code == 5:  # Python 3.12+: no tests found
            warning = f"unittest found no tests ({' '.join(suite) or 'from the repository root'})."
            continue
        if result.exit_code == 0:
            continue
        found = n.unittest(result.stderr, str(inp.ctx.root))
        if result.exit_code != 1 and not found:
            return Outcome(
                error=f"unittest exited with code {result.exit_code}.\n{result.output[-2000:]}",
                findings=findings,
                commands=commands,
            )
        findings.extend(found or n.generic_failure("unittest", "tests", result.output, "unittest reported failures."))
    return Outcome(findings=findings, warning=None if findings else warning, commands=commands)


TEST_SCRIPTS = (
    "tests/run.sh",
    "tests/run_tests.sh",
    "tests/run-tests.sh",
    "scripts/test.sh",
    "scripts/tests.sh",
    "scripts/run_tests.sh",
    "scripts/run-tests.sh",
    "run_tests.sh",
    "run-tests.sh",
    "test.sh",
)


def test_script(ctx: RepositoryContext) -> str | None:
    """The project's own test runner script, when it has one at a conventional path."""
    return next((rel for rel in TEST_SCRIPTS if ctx.has_file(rel)), None)


def test_command(ctx: RepositoryContext, config: Config) -> list[str] | None:
    """What `test-command` runs: `[tool.pyrepnix.tests] command`, else the runner script under bash."""
    if config.test_command:
        return list(config.test_command)
    script = test_script(ctx)
    if script is None:
        return None
    return [shutil.which("bash") or shutil.which("sh") or "/bin/sh", script]


def _test_command(inp: RunInput) -> Outcome:
    argv = test_command(inp.ctx, inp.config)
    if argv is None:
        return Outcome(error="No test command: set [tool.pyrepnix.tests] command.")
    report = inp.ctx.root / inp.config.test_report if inp.config.test_report else None
    try:
        before = report_stamp(inp.ctx.root, report) if report else None
    except (OSError, ValueError, RuntimeError) as error:
        return Outcome(error=f"Invalid test report path {report}: {error}")
    started = time.time_ns()
    result = run_command(argv, inp.ctx.root, inp.timeout)
    label = " ".join(argv)
    if result.spawn_error:
        return Outcome(error=f"`{label}` could not start: {result.spawn_error}", commands=[result])
    if result.timed_out:
        seconds = int(result.duration_ms / 1000)
        return Outcome(
            error=f"`{label}` timed out after {seconds}s. Raise {TESTS_TIMEOUT_KEY} if this is expected.",
            commands=[result],
        )
    outcome = Outcome(commands=[result])
    if result.exit_code != 0:
        outcome.findings = n.generic_failure(
            "test-command", "tests", result.output, f"`{label}` failed (exit {result.exit_code})."
        )
        outcome.findings[0].metadata["command"] = label
    if report is None:
        if result.exit_code == 0:
            outcome.message = "command passed, test count unknown"
        return outcome

    try:
        after = report_stamp(inp.ctx.root, report)
        if after is None:
            raise ValueError("missing report")
        # Allow coarse filesystem timestamp resolution, but never reuse an unchanged file.
        if after == before or after[2] < started - 1_000_000_000:
            raise ValueError("stale report")
        counts = read_counts(report)
        if report_stamp(inp.ctx.root, report) != after:
            raise ValueError("report changed while reading")
    except (OSError, ValueError, RuntimeError) as error:
        outcome.error = f"Incomplete test run ({inp.config.test_report}): {error}."
        return outcome
    outcome.test_counts = counts
    if counts.executed < inp.config.min_executed:
        outcome.error = f"Incomplete test run: executed {counts.executed}, required at least {inp.config.min_executed}."
    if (counts.failed or counts.errored) and not outcome.findings:
        outcome.findings = n.generic_failure("test-command", "tests", "", f"Test report: {counts.summary()}.")
    return outcome


def _pip_licenses(inp: RunInput) -> Outcome:
    result = _exec(inp, ["--format=json", "--with-urls"])
    error = _failed_to_run(result, "pip-licenses")
    if error or result.exit_code != 0:
        return Outcome(error=error or f"pip-licenses failed.\n{result.output[-2000:]}", commands=[result])
    allow = {a.lower() for a in inp.config.license_allow}
    deny = {d.lower() for d in inp.config.license_deny}
    findings = []
    for pkg in json.loads(result.stdout or "[]"):
        name, license_text = pkg.get("Name", "?"), str(pkg.get("License", "UNKNOWN"))
        parts = {p.strip().lower() for p in re.split(r";|\bOR\b|\bAND\b", license_text) if p.strip()}
        denied = parts & deny
        not_allowed = allow and not (parts & allow)
        if denied or not_allowed:
            findings.append(
                Finding(
                    provider="pip-licenses",
                    category="licenses",
                    type="license-policy",
                    severity="error",
                    message=f"{name} {pkg.get('Version', '')} uses {license_text}, "
                    + ("which the policy denies." if denied else "which is not in the allowed list."),
                    rule_id="pip-licenses/policy",
                    metadata={"fingerprint": f"{name}:{license_text}"},
                )
            )
    return Outcome(findings=findings, commands=[result])


CHANGELOG_NAMES = ("changelog", "changes", "history", "news", "releases", "release-notes", "release_notes")


def _is_changelog(rel: str) -> bool:
    """CHANGELOG.md, HISTORY.rst, RELEASES.md ... at the root or in docs/."""
    folder, _, name = rel.rpartition("/")
    return folder in ("", "docs", "doc") and name.lower().split(".")[0] in CHANGELOG_NAMES


def _release_metadata(inp: RunInput) -> Outcome:
    """A built-in check, like RepNix's release check: nothing to install."""
    ctx = inp.ctx
    project = ctx.pyproject.get("project", {})
    findings: list[Finding] = []

    def add(kind: str, message: str, remediation: str) -> None:
        findings.append(
            Finding(
                provider="release-metadata",
                category="release",
                type=kind,
                severity="warning",
                message=message,
                rule_id=f"release-metadata/{kind}",
                file="pyproject.toml",
                remediation=remediation,
            )
        )

    if not ctx.has_file("pyproject.toml"):
        add("missing-pyproject", "There is no pyproject.toml.", "Describe the package in pyproject.toml (PEP 621).")
        return Outcome(findings=findings)
    dynamic = project.get("dynamic", []) or []
    if project and "version" not in project and "version" not in dynamic:
        add("missing-version", "[project] declares no version.", "Set project.version or list it in project.dynamic.")
    for key in ("description", "readme", "license"):
        if project and key not in project and key not in dynamic:
            add(f"missing-{key}", f"[project] has no {key}.", f"Add project.{key} so PyPI shows it.")
    changelogs = [f for f in ctx.files if _is_changelog(f)]
    if not changelogs and not ctx.has_file("changelog.d") and "towncrier" not in ctx.tool:
        add(
            "missing-changelog",
            "No changelog file was found.",
            "Add CHANGELOG.md (or docs/releases.md), or use towncrier fragments.",
        )
    return Outcome(findings=findings)


PYPA_PUBLISH = re.compile(r"uses:\s*['\"]?pypa/gh-action-pypi-publish@")
CLI_PUBLISH = re.compile(r"\b(twine\s+upload|(uv|poetry|flit|hatch|pdm)\s+publish)\b")
TOKEN_INPUT = re.compile(r"^\s*password:\s*\S", re.MULTILINE)
ID_TOKEN_WRITE = re.compile(r"id-token:\s*['\"]?write\b|permissions:\s*['\"]?write-all\b")


def _workflow_text(ctx: RepositoryContext, rel: str) -> str:
    try:
        text = (ctx.root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return re.sub(r"(^|\s)#.*$", "", text, flags=re.MULTILINE)


def publish_workflows(ctx: RepositoryContext) -> list[str]:
    """Workflows that upload the package to PyPI (trusted publishing or a token)."""
    found = []
    for rel in ctx.workflow_files:
        text = _workflow_text(ctx, rel)
        if PYPA_PUBLISH.search(text) or CLI_PUBLISH.search(text):
            found.append(rel)
    return found


def _publish_workflow(inp: RunInput) -> Outcome:
    """Built-in: a workflow that publishes to PyPI should use trusted publishing (OIDC), not a stored token."""
    findings: list[Finding] = []

    def add(rel: str, kind: str, severity: str, message: str, remediation: str) -> None:
        findings.append(
            Finding(
                provider="publish-workflow",
                category="package-health",
                type=kind,
                severity=severity,  # type: ignore[arg-type]
                message=message,
                rule_id=f"publish-workflow/{kind}",
                file=rel,
                remediation=remediation,
            )
        )

    docs = "https://docs.pypi.org/trusted-publishers/"
    for rel in publish_workflows(inp.ctx):
        text = _workflow_text(inp.ctx, rel)
        if TOKEN_INPUT.search(text):
            add(
                rel,
                "token-publishing",
                "info",
                "PyPI publishing uses a stored API token (`password:`).",
                f"Register a trusted publisher on PyPI and drop the token ({docs}).",
            )
        elif not ID_TOKEN_WRITE.search(text):
            add(
                rel,
                "missing-id-token",
                "warning",
                "This workflow publishes to PyPI but never grants `id-token: write`, which trusted publishing needs.",
                f"Add `permissions: id-token: write` to the publishing job ({docs}).",
            )
    return Outcome(findings=findings)


def _twine(inp: RunInput) -> Outcome:
    dist = inp.ctx.root / "dist"
    files = sorted(str(p.relative_to(inp.ctx.root)) for p in dist.glob("*") if p.suffix in (".whl", ".gz"))
    if not files:
        return Outcome(warning="No built distributions in dist/. Run your build first (for example `python -m build`).")
    result = _exec(inp, ["check", "--strict", *files])
    error = _failed_to_run(result, "twine")
    if error:
        return Outcome(error=error, commands=[result])
    if result.exit_code == 0:
        return Outcome(commands=[result])
    return Outcome(
        findings=n.generic_failure("twine", "package-health", result.output, "twine check found problems in dist/."),
        commands=[result],
    )


def _has_tests(ctx: RepositoryContext) -> bool:
    return bool(ctx.test_files)


def _is_library(ctx: RepositoryContext) -> bool:
    return "library" in ctx.roles


def _has_workflows(ctx: RepositoryContext) -> bool:
    return bool(ctx.workflow_files)


def _uses_hypothesis(ctx: RepositoryContext) -> bool:
    for rel in ctx.test_files[:2000]:
        try:
            if re.search(
                r"^\s*(from|import) hypothesis\b", (ctx.root / rel).read_text(encoding="utf-8", errors="replace"), re.M
            ):
                return True
        except OSError:
            continue
    return False


def _bandit_args(ctx: RepositoryContext) -> list[str]:
    args = ["-r", *source_targets(ctx), "-f", "json", "-q"]
    if "bandit" in ctx.tool:
        args[:0] = ["-c", "pyproject.toml"]
    return args


def _bandit_changed_args(ctx: RepositoryContext, paths: list[str]) -> list[str]:
    args = ["-f", "json", "-q", *paths]
    if "bandit" in ctx.tool:
        args[:0] = ["-c", "pyproject.toml"]
    return args


def _pip_audit_args(ctx: RepositoryContext) -> list[str]:
    args = ["-f", "json", "--progress-spinner", "off"]
    if ctx.has_file("requirements.txt") and ctx.venv_bin is None:
        args += ["-r", "requirements.txt"]
    return args


def _mypy_args(ctx: RepositoryContext) -> list[str]:
    args = ["--no-color-output", "--show-column-numbers", "--no-error-summary", "--show-error-codes"]
    if "files" in (ctx.tool.get("mypy") or {}) or ctx.setup_cfg.has_option("mypy", "files"):
        return args
    return [*args, *all_targets(ctx)]


PROVIDERS: tuple[Provider, ...] = (
    # types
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
    # lint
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
    # format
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
    # tests
    Provider(
        id="pytest",
        name="pytest",
        category="tests",
        packages=("pytest",),
        binary="pytest",
        description="Runs your test suite.",
        docs="https://docs.pytest.org/",
        run=_pytest,
        tool_sections=("pytest",),
        config_files=("pytest.ini",),
        ini_sections=(("setup.cfg", "tool:pytest"), ("tox.ini", "pytest")),
        zero_config=True,
        priority="baseline",
    ),
    Provider(
        id="unittest",
        name="unittest",
        category="tests",
        packages=(),
        binary=None,
        description="Runs a standard-library unittest suite with `python -m unittest discover`.",
        docs="https://docs.python.org/3/library/unittest.html",
        run=_unittest,
        usage=r"-m\s+unittest\b",
        configured_check=_imports_unittest,
        applies=lambda ctx: ctx.is_python and bool(ctx.test_files) and not _uses_pytest(ctx) and not test_script(ctx),
    ),
    Provider(
        id="test-command",
        name="Test command",
        category="tests",
        packages=(),
        binary=None,
        description="Runs the project's own test command ([tool.pyrepnix.tests] command, or tests/run.sh).",
        docs="https://github.com/hamilton-sky/pyrepnix#configuration",
        run=_test_command,
        configured_check=lambda ctx, cfg: test_command(ctx, cfg) is not None or bool(cfg.test_report),
        applies=lambda ctx: test_script(ctx) is not None,
        applies_by_config=lambda cfg: bool(cfg.test_command or cfg.test_report),
    ),
    # coverage
    Provider(
        id="coverage",
        name="coverage.py",
        category="coverage",
        packages=("coverage", "pytest-cov"),
        binary="coverage",
        description="Measures which lines your tests run, with an optional minimum.",
        docs="https://coverage.readthedocs.io/",
        run=_coverage,
        tool_sections=("coverage",),
        config_files=(".coveragerc",),
        ini_sections=(
            ("setup.cfg", "coverage:run"),
            ("tox.ini", "coverage:run"),
            ("setup.cfg", "coverage:report"),
            ("tox.ini", "coverage:report"),
        ),
        usage=r"coverage\s+run|--cov\b",
        configured_check=lambda ctx, cfg: cfg.coverage_min is not None,
        applies=_has_tests,
    ),
    # dead code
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
    # security
    Provider(
        id="pip-audit",
        name="pip-audit",
        category="security",
        packages=("pip-audit",),
        binary="pip-audit",
        description="Checks installed or required packages against known vulnerabilities (queries PyPI/OSV online).",
        docs="https://github.com/pypa/pip-audit",
        run=simple("pip-audit", _pip_audit_args, n.pip_audit),
        usage=r"pip-audit",
        zero_config=True,
        priority="baseline",
    ),
    Provider(
        id="osv-scanner",
        name="OSV-Scanner",
        category="security",
        packages=(),
        binary="osv-scanner",
        description="Scans lock files against an offline OSV vulnerability database.",
        docs="https://google.github.io/osv-scanner/",
        run=simple(
            "OSV-Scanner",
            lambda ctx: ["scan", "source", "--offline-vulnerabilities", "--format=json", "--recursive", "."],
            n.osv_scanner,
        ),
        config_files=("osv-scanner.toml",),
        usage=r"osv-scanner",
        zero_config=True,
        binary_only=True,
    ),
    # code security
    Provider(
        id="bandit",
        name="Bandit",
        category="code-security",
        packages=("bandit",),
        binary="bandit",
        description="Finds common security issues in Python source code.",
        docs="https://bandit.readthedocs.io/",
        run=simple("Bandit", _bandit_args, n.bandit, changed_args=_bandit_changed_args),
        file_types=(".py",),
        tool_sections=("bandit",),
        config_files=(".bandit",),
        usage=r"(^|[\s/'\"])bandit([\s'\"]|$)",
        zero_config=True,
    ),
    Provider(
        id="semgrep",
        name="Semgrep",
        category="code-security",
        packages=("semgrep",),
        binary="semgrep",
        description="Runs your repository's own Semgrep rules.",
        docs="https://semgrep.dev/docs/",
        run=simple(
            "Semgrep",
            lambda ctx: ["scan", "--json", "--metrics", "off", "--config", ".semgrep.yml", "--error"],
            n.semgrep,
        ),
        config_files=(".semgrep.yml",),
        priority="advanced",
    ),
    # property-based testing (runs inside the test suite)
    Provider(
        id="hypothesis",
        name="Hypothesis",
        category="property-testing",
        packages=("hypothesis",),
        binary=None,
        description="Property-based tests that run inside pytest.",
        docs="https://hypothesis.readthedocs.io/",
        run=None,
        configured_check=lambda ctx, cfg: _uses_hypothesis(ctx),
        priority="advanced",
        applies=_has_tests,
    ),
    # architecture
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
    # secrets
    Provider(
        id="gitleaks",
        name="Gitleaks",
        category="secrets",
        packages=(),
        binary="gitleaks",
        description="Finds committed credentials and other secrets.",
        docs="https://github.com/gitleaks/gitleaks",
        run=_with_report_file(
            "Gitleaks",
            lambda inp, report: [
                "detect",
                "--source",
                ".",
                "--no-banner",
                "--redact",
                "--report-format",
                "json",
                "--report-path",
                str(report),
                "--exit-code",
                "1",
            ],
            n.gitleaks,
        ),
        config_files=(".gitleaks.toml",),
        usage=r"gitleaks",
        zero_config=True,
        binary_only=True,
    ),
    # licenses
    Provider(
        id="pip-licenses",
        name="pip-licenses",
        category="licenses",
        packages=("pip-licenses",),
        binary="pip-licenses",
        description="Checks installed dependency licenses against your allow/deny policy.",
        docs="https://github.com/raimon49/pip-licenses",
        run=_pip_licenses,
        configured_check=lambda ctx, cfg: bool(cfg.license_allow or cfg.license_deny),
        priority="advanced",
    ),
    # documentation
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
    # release
    Provider(
        id="release-metadata",
        name="Release metadata",
        category="release",
        packages=(),
        binary=None,
        description="Built-in check for a version, description, readme, license, and changelog.",
        docs="https://packaging.python.org/en/latest/specifications/pyproject-toml/",
        run=_release_metadata,
        zero_config=True,
        applies=_is_library,
    ),
    # CI
    Provider(
        id="actionlint",
        name="actionlint",
        category="ci",
        packages=(),
        binary="actionlint",
        description="Checks GitHub Actions workflow syntax and expressions.",
        docs="https://github.com/rhysd/actionlint",
        run=simple("actionlint", lambda ctx: ["-format", "{{json .}}"], n.actionlint),
        zero_config=True,
        binary_only=True,
        priority="optional",
        applies=_has_workflows,
    ),
    Provider(
        id="zizmor",
        name="zizmor",
        category="ci",
        packages=("zizmor",),
        binary="zizmor",
        description="Finds security problems in GitHub Actions workflows.",
        docs="https://docs.zizmor.sh/",
        run=simple(
            "zizmor",
            lambda ctx: ["--format", "json", "--offline", ".github/workflows"],
            n.zizmor,
            finding_codes=tuple(range(1, 20)),
        ),
        config_files=("zizmor.yml", ".github/zizmor.yml"),
        usage=r"zizmor",
        zero_config=True,
        applies=_has_workflows,
    ),
    # package health
    Provider(
        id="validate-pyproject",
        name="validate-pyproject",
        category="package-health",
        packages=("validate-pyproject",),
        binary="validate-pyproject",
        description="Validates pyproject.toml against the packaging standards.",
        docs="https://validate-pyproject.readthedocs.io/",
        run=lambda inp: _validate_pyproject(inp),
        zero_config=True,
        applies=lambda ctx: _is_library(ctx) and ctx.has_file("pyproject.toml"),
    ),
    Provider(
        id="publish-workflow",
        name="PyPI publishing",
        category="package-health",
        packages=(),
        binary=None,
        description="Built-in check that a workflow publishing to PyPI uses trusted publishing.",
        docs="https://docs.pypi.org/trusted-publishers/",
        run=_publish_workflow,
        zero_config=True,
        applies=lambda ctx: bool(publish_workflows(ctx)),
    ),
    Provider(
        id="twine",
        name="twine check",
        category="package-health",
        packages=("twine",),
        binary="twine",
        description="Checks that built distributions will render correctly on PyPI.",
        docs="https://twine.readthedocs.io/",
        run=_twine,
        usage=r"twine\s+check",
        applies=_is_library,
    ),
)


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


def _validate_pyproject(inp: RunInput) -> Outcome:
    result = _exec(inp, ["pyproject.toml"])
    error = _failed_to_run(result, "validate-pyproject")
    if error:
        return Outcome(error=error, commands=[result])
    if result.exit_code == 0:
        return Outcome(commands=[result])
    finding = n.generic_failure("validate-pyproject", "package-health", result.output, "pyproject.toml is not valid.")[
        0
    ]
    finding.file = "pyproject.toml"
    return Outcome(findings=[finding], commands=[result])


PROVIDERS_BY_ID = {provider.id: provider for provider in PROVIDERS}
