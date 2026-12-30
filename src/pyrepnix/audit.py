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
    "interactions": "playwright-interactions",
    "visual-regression": "playwright-visual",
    "runtime-accessibility": "playwright-accessibility",
    "framework": "django-check",
    "monorepo": "monorepo",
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
    "interactions": "Exercise real interactions with a project-owned pytest-playwright suite.",
    "visual-regression": "Compare screenshots against reviewed project baselines.",
    "runtime-accessibility": "Run accessibility checks on rendered pages.",
    "framework": "Check deployment readiness, migrations or route contracts for your framework.",
    "monorepo": "Check workspace dependencies and Python version constraints for conflicts.",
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
    "performance": "Configure [tool.pyrepnix.performance] with a baseline and either a report or run = true.",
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


def scope_report(ctx: RepositoryContext, config: Config) -> dict[str, Any]:
    """Inventory member-local configuration and capability gaps without executing checks."""
    from pyrepnix.core.capabilities import capabilities_for_category, capabilities_for_provider
    from pyrepnix.repository.workspace import members

    scopes: list[dict[str, Any]] = []
    recommendations = []
    providers = providers_for(config)
    for path, member in members(ctx).items():
        # Workspace consistency is inherently a root-level check.
        provider_contexts = {
            provider.id: ctx if path == "." and provider.id == "monorepo" else member for provider in providers
        }
        statuses = {
            provider.id: ProviderStatus(provider, detect(provider, provider_contexts[provider.id], config))
            for provider in providers
        }
        categories = []
        for category in CATEGORY_IDS:
            mode = config.mode(category, path)
            relevant = [
                status
                for status in statuses.values()
                if category in status.provider.categories
                and provider_applies(status.provider, provider_contexts[status.provider.id], config)
            ]
            capabilities = []
            for capability in capabilities_for_category(category):
                candidates = [
                    status for status in relevant if capability in capabilities_for_provider(status.provider.id)
                ]
                active = [status.provider.id for status in candidates if status.detection.active]
                available = [
                    status
                    for status in candidates
                    if status.provider.id not in config.disabled_providers
                    and not (config.test_command and status.provider.id in ("pytest", "unittest"))
                ]
                if mode == "off":
                    state = "off"
                elif capability.id == "workspace-dependencies" and not config.check_dependency_consistency:
                    state = "disabled"
                elif active:
                    state = "covered"
                elif capability.id == "scope-coverage" and path == "." and len(ctx.scopes) > 1:
                    state = "inventoried"
                elif not candidates:
                    state = "not-applicable"
                elif not available:
                    state = "disabled"
                else:
                    state = "missing"
                capabilities.append(
                    {
                        "id": capability.id,
                        "description": capability.description,
                        "coverage": state,
                        "providers": [status.provider.id for status in candidates],
                        "activeProviders": active,
                    }
                )
                if state != "missing":
                    continue
                selected = min(
                    available,
                    key=lambda status: (
                        not status.detection.configured,
                        not status.detection.installed,
                        status.provider.id != DEFAULT_PROVIDER[category],
                        status.provider.id,
                    ),
                )
                rec = _scope_recommendation(selected, member, category, mode, path, capability.id)
                recommendations.append(rec)
            active_providers = [status.provider.id for status in relevant if status.detection.active]
            custom = [check.id for check in config.custom_checks if check.category == category]
            if mode == "off":
                coverage = "off"
            elif active_providers or custom:
                coverage = "covered"
            elif any(
                status.detection.configured or (status.detection.installed and not status.provider.builtin)
                for status in relevant
            ):
                coverage = "partial"
            elif relevant:
                coverage = "missing"
            else:
                coverage = "not-applicable"
            categories.append(
                {
                    "category": category,
                    "label": category_label(category),
                    "mode": mode,
                    "coverage": coverage,
                    "capabilities": capabilities,
                    "activeProviders": active_providers,
                    "customChecks": custom,
                    "providers": [
                        {
                            "id": status.provider.id,
                            "state": ("disabled" if status.provider.id in config.disabled_providers else status.state),
                            "evidence": status.detection.evidence,
                        }
                        for status in relevant
                    ],
                }
            )
        scopes.append(
            {
                "path": path,
                "roles": member.roles,
                "frameworks": member.frameworks,
                "pythonFiles": len(member.source_files),
                "testFiles": len(member.test_files),
                "categories": categories,
            }
        )
    recommendations.sort(key=lambda rec: (rec["rank"], rec["scope"], rec["category"], rec["provider"]))
    # One installation/configuration action can close multiple capability gaps.
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for rec in recommendations:
        key = (rec["scope"], rec["provider"])
        if key in unique:
            unique[key]["capabilities"].extend(rec["capabilities"])
            unique[key]["categories"].extend(c for c in rec["categories"] if c not in unique[key]["categories"])
        else:
            unique[key] = rec
    return {
        "schemaVersion": 1,
        "evidenceKind": "configuration-inventory",
        "executed": False,
        "verified": False,
        "scopes": scopes,
        "recommendations": list(unique.values()),
        "missingRequired": [
            f"{category['category']}@{scope['path']}"
            for scope in scopes
            for category in scope["categories"]
            if category["mode"] == "required" and category["coverage"] != "covered"
        ],
    }


def _scope_recommendation(
    status: ProviderStatus,
    ctx: RepositoryContext,
    category: str,
    mode: str,
    path: str,
    capability: str,
) -> dict[str, Any]:
    provider = status.provider
    rank = {"baseline": 1, "optional": 3, "advanced": 4}[provider.priority]
    if mode == "required":
        rank = 0
    elif category in ("security", "code-security", "secrets") and "web-app" in ctx.roles:
        rank = 1
    elif category in ("release", "package-health", "api-compatibility") and "library" in ctx.roles:
        rank = min(rank, 2)
    install = []
    if not status.detection.installed:
        if provider.binary_only:
            install.append(f"install the `{provider.binary}` binary ({provider.docs})")
        elif provider.packages:
            install.append(install_hint(ctx, provider.packages[0]))
    reason = REASONS[category] if provider.id == DEFAULT_PROVIDER[category] else provider.description
    if status.detection.configured and not status.detection.installed:
        reason += f" Install {provider.name} to use the existing configuration."
    elif status.detection.installed and not status.detection.configured and not provider.zero_config:
        reason += f" Configure {provider.name} for this scope."
    if category == "monorepo":
        reason += " Enable [tool.pyrepnix.workspace] to run dependency and Python-version checks."
    return {
        "provider": provider.id,
        "scope": path,
        "category": category,
        "categories": [category],
        "capabilities": [capability],
        "priority": provider.priority,
        "rank": rank,
        "reason": reason,
        "install": install,
        "state": status.state,
        "roles": ctx.roles,
    }


def explain(ctx: RepositoryContext, config: Config, category: str) -> dict[str, Any]:
    """Describe applicable capability gaps and their context for one category."""
    if category not in CATEGORY_IDS:
        raise ValueError(f"Unknown category: {category}")
    report = scope_report(ctx, config)
    report["category"] = category
    report["description"] = category_description(category)
    for scope in report["scopes"]:
        scope["categories"] = [item for item in scope["categories"] if item["category"] == category]
    report["recommendations"] = [rec for rec in report["recommendations"] if category in rec["categories"]]
    report["missingRequired"] = [gap for gap in report["missingRequired"] if gap.startswith(category + "@")]
    return report


def render_insights(data: dict[str, Any]) -> str:
    lines = ["# Coverage inventory", "", "Configuration inventory only. No checks executed or verified."]
    if "category" in data:
        lines.extend(["", f"## {category_label(data['category'])}", data["description"]])
    for scope in data["scopes"]:
        lines.extend(["", f"## {scope['path']} ({', '.join(scope['roles'])})"])
        for category in scope["categories"]:
            lines.append(f"- **{category['label']}** ({category['mode']}): {category['coverage']}")
            for capability in category["capabilities"]:
                ids = ", ".join(capability["activeProviders"])
                detail = f" ({ids})" if ids else ""
                lines.append(f"  - {capability['id']}: {capability['coverage']}{detail}. {capability['description']}")
            if "category" in data:
                for provider in category["providers"]:
                    lines.append(f"  - {provider['id']}: {provider['state']}")
                    lines.extend(f"    - {evidence}" for evidence in provider["evidence"])
    lines.extend(["", "## Recommendations"])
    for rec in data["recommendations"]:
        lines.append(f"- **{rec['scope']} / {rec['provider']}** ({rec['priority']}): {rec['reason']}")
        for hint in rec["install"]:
            lines.append(f"  - {hint}")
    if not data["recommendations"]:
        lines.append("No applicable capability gaps to recommend.")
    return "\n".join(lines)
