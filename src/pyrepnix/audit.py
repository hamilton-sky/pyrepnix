"""`pyrepnix audit`: a read-only inventory of what the repository already checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pyrepnix.config.settings import Config
from pyrepnix.core.categories import CATEGORY_IDS, category_description, category_label
from pyrepnix.core.models import Coverage, Detection, Recommendation
from pyrepnix.plugins import providers_for
from pyrepnix.providers.base import Provider, detect, install_hint, provider_applies
from pyrepnix.providers.catalog import PROVIDERS_BY_ID
from pyrepnix.repository.detect import RepositoryContext

DEFAULT_PROVIDER = {
    "types": "mypy",
    "lint": "ruff",
    "format": "ruff-format",
    "tests": "pytest",
    "coverage": "coverage",
    "dead-code": "vulture",
    "duplication": "pylint",
    "security": "pip-audit",
    "code-security": "bandit",
    "property-testing": "hypothesis",
    "architecture": "import-linter",
    "secrets": "gitleaks",
    "licenses": "pip-licenses",
    "documentation": "codespell",
    "release": "release-metadata",
    "ci": "actionlint",
    "package-health": "validate-pyproject",
    "api-compatibility": "api-compatibility",
    "performance": "performance",
}

REASONS = {
    "types": "Annotations are only useful when something checks them.",
    "lint": "A fast linter catches unused imports, undefined names, and risky patterns in seconds.",
    "format": "A formatter ends style debates and keeps diffs small.",
    "tests": "Tests are the main protection against regressions.",
    "coverage": "Coverage shows which code your tests never reach.",
    "dead-code": "Unused code and dependencies add maintenance cost and attack surface.",
    "duplication": "Copies of the same logic drift apart when only one is fixed.",
    "security": "Known-vulnerable dependencies are the most common supply-chain risk.",
    "code-security": "Static security rules catch shell injection, unsafe YAML/pickle loading, and weak crypto.",
    "property-testing": "Generated inputs find edge cases hand-written examples miss.",
    "architecture": "Import contracts keep layers from depending on each other the wrong way.",
    "secrets": "Committed credentials are hard to remove once pushed.",
    "licenses": "A license policy stops incompatible dependencies before release.",
    "documentation": "Typos in docs and messages are cheap to catch automatically.",
    "release": "Packages need a version, description, license, and changelog before publishing.",
    "ci": "Broken or unsafe workflows fail late or leak secrets.",
    "package-health": "Invalid pyproject metadata breaks builds and uploads.",
    "api-compatibility": (
        "Configure [tool.pyrepnix.api-compatibility] paths and save a baseline with pyrepnix snapshot api."
    ),
    "performance": "Configure [tool.pyrepnix.performance] baseline and report paths to compare benchmark results.",
}


@dataclass
class ProviderStatus:
    provider: Provider
    detection: Detection

    @property
    def state(self) -> str:
        if self.detection.active:
            return "active"
        if self.detection.installed:
            return "installed, not configured"
        if self.detection.configured:
            return "configured, not installed"
        return "not installed"


@dataclass
class CategoryAudit:
    category: str
    coverage: Coverage
    mode: str
    providers: list[ProviderStatus] = field(default_factory=list)
    recommendation: Recommendation | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "category": self.category,
            "label": category_label(self.category),
            "description": category_description(self.category),
            "coverage": self.coverage,
            "mode": self.mode,
            "providers": [
                {
                    "id": s.provider.id,
                    "name": s.provider.name,
                    "state": s.state,
                    "evidence": s.detection.evidence,
                }
                for s in self.providers
            ],
        }
        if self.recommendation:
            r = self.recommendation
            data["recommendation"] = {
                "provider": r.provider,
                "priority": r.priority,
                "reason": r.reason,
                "install": r.install,
            }
        return data


@dataclass
class AuditReport:
    ctx: RepositoryContext
    categories: list[CategoryAudit]

    @property
    def recommendations(self) -> list[Recommendation]:
        order = {"baseline": 0, "optional": 1, "advanced": 2}
        recs = [c.recommendation for c in self.categories if c.recommendation]
        return sorted(recs, key=lambda r: order[r.priority])

    @property
    def missing_required(self) -> list[str]:
        return [c.category for c in self.categories if c.mode == "required" and c.coverage != "covered"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "repository": {
                "root": str(self.ctx.root),
                "envManager": self.ctx.env_manager,
                "envManagerEvidence": self.ctx.env_manager_evidence,
                "roles": self.ctx.roles,
                "frameworks": self.ctx.frameworks,
                "pythonFiles": len(self.ctx.source_files),
                "testFiles": len(self.ctx.test_files),
                "ci": "github-actions" if self.ctx.has_ci else None,
                "diagnostics": self.ctx.diagnostics,
            },
            "scopes": [{"path": s.path, "name": s.name, "hasTests": s.has_tests} for s in self.ctx.scopes],
            "categories": [c.to_dict() for c in self.categories],
        }


def _recommend(category: str, ctx: RepositoryContext) -> Recommendation | None:
    provider = PROVIDERS_BY_ID[DEFAULT_PROVIDER[category]]
    if not provider.applies(ctx):
        return None
    install: list[str] = []
    if provider.binary_only:
        install.append(f"install the `{provider.binary}` binary ({provider.docs})")
    elif provider.packages:
        install.append(install_hint(ctx, provider.packages[0]))
    reason = REASONS[category]
    if category == "licenses":
        reason += " Add [tool.pyrepnix.policies.licenses] allow/deny lists to activate it."
    elif category == "architecture":
        reason += " It needs project-specific contracts in [tool.importlinter]."
    elif category == "coverage":
        reason += " Configure [tool.coverage] or set [tool.pyrepnix.policies.coverage] lines."
    elif category == "property-testing":
        reason += " Write @given tests; they run inside pytest."
    return Recommendation(
        provider=provider.id, category=category, priority=provider.priority, reason=reason, install=install
    )


def run_audit(ctx: RepositoryContext, config: Config) -> AuditReport:
    statuses: dict[str, list[ProviderStatus]] = {c: [] for c in CATEGORY_IDS}
    plugin_ids = {provider.id for provider in config.plugins}
    for provider in providers_for(config):
        status = ProviderStatus(provider, detect(provider, ctx, config))
        for category in provider.categories:
            statuses[category].append(status)
    categories: list[CategoryAudit] = []
    for category in CATEGORY_IDS:
        mode = config.mode(category)
        relevant = [s for s in statuses[category] if provider_applies(s.provider, ctx, config)]
        # Built-ins such as unittest are always available, even in projects that never use them.
        shown = [
            s
            for s in relevant
            if s.detection.active
            or s.detection.configured
            or (s.detection.installed and not s.provider.builtin)
            or s.provider.id in plugin_ids
        ]
        has_custom = any(c.category == category for c in config.custom_checks)
        coverage: Coverage
        if mode == "off":
            coverage = "off"
        elif not relevant and not has_custom:
            coverage = "not-applicable"
        elif has_custom or any(s.detection.active for s in relevant):
            coverage = "covered"
        elif shown:
            coverage = "partial"
        else:
            coverage = "missing"
        recommendation = None
        if coverage == "missing":
            recommendation = _recommend(category, ctx)
        elif coverage == "partial":
            partial = shown[0].provider
            how = (
                "add its configuration or use it in pre-commit, tox, nox, a Makefile or CI"
                if shown[0].detection.installed
                else f"install it ({install_hint(ctx, partial.packages[0]) if partial.packages else partial.docs})"
            )
            recommendation = Recommendation(
                provider=partial.id,
                category=category,
                priority=partial.priority,
                reason=f"{partial.name} is {shown[0].state}; {how} so pyrepnix can run it.",
            )
        categories.append(CategoryAudit(category, coverage, mode, shown, recommendation))
    return AuditReport(ctx, categories)
