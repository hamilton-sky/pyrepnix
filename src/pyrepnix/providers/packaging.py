"""Release metadata, distribution checks and publishing providers."""

from __future__ import annotations

import re

from pyrepnix.core.models import Finding
from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.execution import _exec, _failed_to_run
from pyrepnix.repository.detect import RepositoryContext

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


def _is_library(ctx: RepositoryContext) -> bool:
    return "library" in ctx.roles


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


RELEASE_PROVIDERS: tuple[Provider, ...] = (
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
)


PACKAGE_HEALTH_PROVIDERS: tuple[Provider, ...] = (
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
