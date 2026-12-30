"""Static workspace consistency checks."""

from __future__ import annotations

from collections import defaultdict
from itertools import combinations

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.repository.detect import RepositoryContext, normalize_name
from pyrepnix.repository.workspace import members


def _requirements(ctx: RepositoryContext) -> list[Requirement]:
    project = ctx.pyproject.get("project", {})
    specs = list(project.get("dependencies", []) or [])
    specs.extend(spec for group in project.get("optional-dependencies", {}).values() for spec in group)
    specs.extend(spec for group in ctx.pyproject.get("dependency-groups", {}).values() for spec in group)
    poetry = ctx.tool.get("poetry", {})
    for key in ("dependencies", "dev-dependencies"):
        for name, value in poetry.get(key, {}).items():
            if name.lower() != "python" and isinstance(value, str):
                specs.append(f"{name}{value}" if value.startswith((">", "<", "=", "!", "~")) else f"{name}=={value}")
    for file in ctx.files:
        if not (file.startswith("requirements/") or ("/" not in file and file.startswith("requirements"))):
            continue
        if not file.endswith((".txt", ".in")):
            continue
        try:
            specs.extend((ctx.root / file).read_text(encoding="utf-8").splitlines())
        except (OSError, UnicodeError):
            continue
    requirements = []
    for spec in specs:
        if not isinstance(spec, str):
            continue
        try:
            requirements.append(Requirement(spec.split(" #", 1)[0].strip()))
        except InvalidRequirement:
            continue
    return requirements


def _pin_conflict(left: Requirement, right: Requirement) -> bool:
    if left.marker != right.marker or left.url or right.url:
        return False
    for pinned, other in ((left, right), (right, left)):
        for spec in pinned.specifier:
            if (
                spec.operator == "=="
                and "*" not in spec.version
                and not other.specifier.contains(spec.version, prereleases=True)
            ):
                return True
    return False


def _python(ctx: RepositoryContext) -> str | None:
    value = ctx.pyproject.get("project", {}).get("requires-python")
    if value is None:
        value = ctx.tool.get("poetry", {}).get("dependencies", {}).get("python")
    return value if isinstance(value, str) else None


def _disjoint(left: str, right: str) -> bool:
    """Prove disjointness from bounds; unsupported syntax cannot prove a conflict."""
    lower: list[tuple[Version, bool]] = []
    upper: list[tuple[Version, bool]] = []
    try:
        specs = SpecifierSet(f"{left},{right}")
        for spec in specs:
            if spec.operator not in ("==", ">=", ">", "<=", "<", "~=") or "*" in spec.version:
                continue
            version = Version(spec.version)
            if spec.operator in ("==", ">=", ">", "~="):
                lower.append((version, spec.operator != ">"))
            if spec.operator in ("==", "<=", "<"):
                upper.append((version, spec.operator != "<"))
            if spec.operator == "~=":
                prefix = version.release[:-1]
                ceiling = (*prefix[:-1], prefix[-1] + 1)
                upper.append((Version(".".join(map(str, ceiling))), False))
    except (InvalidSpecifier, InvalidVersion):
        return False
    return any(lo > hi or (lo == hi and not (li and ui)) for lo, li in lower for hi, ui in upper)


def _run(inp: RunInput) -> Outcome:
    workspaces = members(inp.ctx)
    findings: list[Finding] = []
    requirements: dict[str, list[tuple[str, Requirement]]] = defaultdict(list)

    def add(kind: str, left: str, right: str, message: str, key: str) -> None:
        findings.append(
            Finding(
                provider="monorepo",
                category="monorepo",
                type=kind,
                severity="warning",
                message=message,
                rule_id=f"monorepo/{kind}",
                scope=right,
                file="pyproject.toml" if right == "." else f"{right}/pyproject.toml",
                remediation="Align workspace constraints where the members share an environment.",
                metadata={"fingerprint": f"{left}:{right}:{key}", "members": [left, right]},
            )
        )

    if inp.config.check_dependency_consistency:
        for path, ctx in workspaces.items():
            for req in _requirements(ctx):
                requirements[normalize_name(req.name)].append((path, req))
        for name, declarations in sorted(requirements.items()):
            seen = set()
            for (left, a), (right, b) in combinations(declarations, 2):
                if left != right and (left, right) not in seen and _pin_conflict(a, b):
                    add("dependency-conflict", left, right, f"{left} requires {a}; {right} requires {b}.", name)
                    seen.add((left, right))

    if inp.config.check_python_versions:
        for (left, first_member), (right, second_member) in combinations(workspaces.items(), 2):
            first, second = _python(first_member), _python(second_member)
            if first and second and _disjoint(first, second):
                add(
                    "python-version-conflict",
                    left,
                    right,
                    f"{left} requires Python {first}; {right} requires Python {second}.",
                    "python",
                )
    return Outcome(findings=findings)


MONOREPO = Provider(
    id="monorepo",
    name="Workspace consistency",
    category="monorepo",
    packages=(),
    binary=None,
    description="Checks for conflicting dependency versions and Python requirements across workspace members.",
    docs="",
    run=_run,
    applies=lambda ctx: len(ctx.scopes) > 1,
    configured_check=lambda ctx, config: config.workspace_enabled,
)
