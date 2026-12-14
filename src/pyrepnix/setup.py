"""`pyrepnix setup`: turn audit's baseline recommendations into a plan of packages and `[tool.X]` sections."""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, field
from typing import Any

from pyrepnix.audit import run_audit
from pyrepnix.config.settings import Config
from pyrepnix.providers.base import Provider, detect
from pyrepnix.providers.catalog import PROVIDERS, PROVIDERS_BY_ID
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.repository.toml import TOMLDecodeError, loads_toml

CONFLICT_PAIRS = (
    ("black", "ruff-format"),
    ("mypy", "pyright"),
    ("flake8", "ruff"),
)
ENV_FILES = ("uv.lock", "poetry.lock", "pdm.lock", "Pipfile", "Pipfile.lock", "hatch.toml")
INSTALL_PREFIX = {
    "uv": ["uv", "add", "--dev"],
    "poetry": ["poetry", "add", "--group", "dev"],
    "pdm": ["pdm", "add", "-dG", "dev"],
    "pipenv": ["pipenv", "install", "--dev"],
    "pip": ["python", "-m", "pip", "install"],
}
NO_CONFIG_FALLBACK = "it needs project-specific configuration; see its documentation."


class SetupError(Exception):
    """A request the plan cannot honour (an unknown provider id)."""


@dataclass
class PlannedSection:
    provider: str
    table: str
    text: str


@dataclass
class SetupPlan:
    root: str
    env_manager: str
    select: list[str] | None
    providers: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    install_argv: list[str] | None = None
    install_manual: str | None = None
    sections: list[PlannedSection] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    files: dict[str, str | None] = field(default_factory=dict)

    @property
    def nothing_to_add(self) -> bool:
        return not self.packages and not self.sections

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "kind": "pyrepnix-setup-plan",
            "root": self.root,
            "envManager": self.env_manager,
            "select": self.select,
            "providers": self.providers,
            "packages": self.packages,
            "install": {"argv": self.install_argv, "manual": self.install_manual},
            "sections": [{"provider": s.provider, "table": s.table, "text": s.text} for s in self.sections],
            "manual": self.manual,
            "conflicts": self.conflicts,
            "files": self.files,
            "nothingToAdd": self.nothing_to_add,
        }


def _sha256(ctx: RepositoryContext, rel: str) -> str | None:
    try:
        return hashlib.sha256((ctx.root / rel).read_bytes()).hexdigest()
    except OSError:
        return None


def _install(ctx: RepositoryContext, packages: list[str]) -> tuple[list[str] | None, str | None]:
    if not packages:
        return None, None
    names = " ".join(packages)
    if ctx.env_manager == "hatch":
        return None, f"add {names} to a Hatch environment's dependencies"
    if ctx.env_manager == "pip" and ctx.venv_bin is None:
        return (
            None,
            f"create a virtual environment, then run: python -m pip install {names} (and add to your dev requirements)",
        )
    return [*INSTALL_PREFIX.get(ctx.env_manager, INSTALL_PREFIX["pip"]), *packages], None


def _section_conflict(old_text: str, old: dict[str, Any], section: PlannedSection) -> str | None:
    separator = "" if not old_text or old_text.endswith("\n") else "\n"
    try:
        new = loads_toml(f"{old_text}{separator}\n{section.text}")
    except TOMLDecodeError as error:
        return f"appending [{section.table}] to pyproject.toml would not be valid TOML: {error}"
    expected = copy.deepcopy(old)
    node = expected
    for part in section.table.split("."):
        child = node.setdefault(part, {})
        if not isinstance(child, dict):
            return f"appending [{section.table}] would change an existing value"
        node = child
    if new != expected:
        return f"appending [{section.table}] would change existing values in pyproject.toml"
    return None


def _manual_reason(provider: Provider, reasons: dict[str, str]) -> str:
    return reasons.get(provider.id, NO_CONFIG_FALLBACK)


def build_plan(ctx: RepositoryContext, config: Config, select: list[str] | None) -> SetupPlan:
    report = run_audit(ctx, config)
    reasons = {r.provider: r.reason for r in report.recommendations}
    if select is None:
        ids = [r.provider for r in report.recommendations if r.priority == "baseline"]
    else:
        unknown = [i for i in select if i not in PROVIDERS_BY_ID]
        if unknown:
            valid = ", ".join(sorted(p.id for p in PROVIDERS))
            raise SetupError(f"unknown provider id(s): {', '.join(unknown)}. Valid ids: {valid}")
        ids = list(select)
    ids = list(dict.fromkeys(ids))

    plan = SetupPlan(root=str(ctx.root), env_manager=ctx.env_manager, select=select)
    planned: list[str] = []
    for provider_id in ids:
        provider = PROVIDERS_BY_ID[provider_id]
        detection = detect(provider, ctx, config)
        if detection.active:
            continue
        planned.append(provider_id)
        if not provider.applies(ctx):
            plan.manual.append(f"{provider.name}: does not apply to this repository, so nothing is added.")
            continue
        if provider.binary_only:
            plan.manual.append(f"{provider.name}: install the `{provider.binary}` binary ({provider.docs}).")
            continue
        if provider.packages and not detection.installed and provider.packages[0] not in plan.packages:
            plan.packages.append(provider.packages[0])
        if provider.zero_config or detection.configured:
            continue
        project_specific = (
            provider.configured_check is not None or provider.id == "import-linter" or not provider.tool_sections
        )
        if project_specific:
            plan.manual.append(f"{provider.name}: {_manual_reason(provider, reasons)}")
        else:
            table = f"tool.{provider.tool_sections[0]}"
            plan.sections.append(PlannedSection(provider.id, table, f"[{table}]\n"))
    plan.providers = planned
    plan.install_argv, plan.install_manual = _install(ctx, plan.packages)

    active_cache: dict[str, bool] = {}

    def is_active(provider_id: str) -> bool:
        if provider_id not in active_cache:
            active_cache[provider_id] = detect(PROVIDERS_BY_ID[provider_id], ctx, config).active
        return active_cache[provider_id]

    for a, b in CONFLICT_PAIRS:
        if (a in planned and (b in planned or is_active(b))) or (b in planned and is_active(a)):
            plan.conflicts.append(
                {"providers": [a, b], "reason": f"{a} and {b} do the same job; choose one of them with --select."}
            )

    parse_errors = [d for d in ctx.diagnostics if d.startswith("pyproject.toml")]
    for diagnostic in parse_errors:
        plan.conflicts.append({"providers": [], "reason": diagnostic})
    if not parse_errors:
        path = ctx.root / "pyproject.toml"
        old_text = path.read_text(encoding="utf-8") if path.is_file() else ""
        for section in plan.sections:
            reason = _section_conflict(old_text, ctx.pyproject, section)
            if reason:
                plan.conflicts.append({"providers": [section.provider], "reason": reason})

    plan.files["pyproject.toml"] = _sha256(ctx, "pyproject.toml")
    for name in ENV_FILES:
        if name in ctx.files:
            plan.files[name] = _sha256(ctx, name)
    return plan
