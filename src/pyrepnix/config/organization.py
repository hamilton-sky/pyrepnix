"""Explicit local organization policy and read-only configuration drift inventory."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from pyrepnix.audit import run_audit, scope_report
from pyrepnix.config.settings import Config, ConfigError, load_config
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.models import SEVERITY_ORDER
from pyrepnix.providers.base import detect
from pyrepnix.providers.catalog import PROVIDERS_BY_ID
from pyrepnix.repository.detect import RepositoryContext, detect_repository
from pyrepnix.repository.toml import TOMLDecodeError, loads_toml

LIMITS = {
    "min-lines": ("coverage_min", 0, 100),
    "min-branches": ("coverage_branches", 0, 100),
    "min-changed-lines": ("coverage_changed_lines", 0, 100),
    "max-complexity": ("max_complexity", 1, 1e12),
    "max-wheel-size-mb": ("max_wheel_size_mb", 0, 1e12),
}


def _read_policy(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        content = path.read_bytes()
        data = loads_toml(content.decode("utf-8"))
    except (OSError, UnicodeError, TOMLDecodeError) as error:
        raise ConfigError(f"Organization policy could not be read: {error}") from error
    if set(data) != {"policy"} or not isinstance(data["policy"], dict):
        raise ConfigError("Organization policy requires a single [policy] table.")
    rules = data["policy"]
    unknown = set(rules) - {"name", "version", "required-categories", "severity-threshold", *LIMITS}
    if unknown:
        raise ConfigError(f"Unknown organization policy keys: {', '.join(sorted(unknown))}.")
    for key in ("name", "version"):
        if not isinstance(rules.get(key), str) or not rules[key].strip():
            raise ConfigError(f"policy.{key} must be a nonempty string.")
    required = rules.get("required-categories", [])
    if (
        not isinstance(required, list)
        or any(not isinstance(category, str) or category not in CATEGORY_IDS for category in required)
        or len(set(required)) != len(required)
    ):
        raise ConfigError("policy.required-categories must contain unique known categories.")
    threshold = rules.get("severity-threshold")
    if "severity-threshold" in rules and (not isinstance(threshold, str) or threshold not in SEVERITY_ORDER):
        raise ConfigError("policy.severity-threshold must be info, warning, or error.")
    for key, (_, low, high) in LIMITS.items():
        if key not in rules:
            continue
        value = rules[key]
        if (
            type(value) not in (int, float)
            or not low <= value <= high
            or (key == "max-complexity" and type(value) is not int)
            or (key == "max-wheel-size-mb" and value == 0)
        ):
            raise ConfigError(f"Invalid numeric organization policy limit: {key}.")
    metadata = {
        "name": rules["name"],
        "version": rules["version"],
        "path": str(path.resolve()),
        "sha256": hashlib.sha256(content).hexdigest(),
    }
    return rules, metadata


def _merge(
    config: Config, rules: dict[str, Any], metadata: dict[str, Any], ctx: RepositoryContext | None = None
) -> dict[str, Any]:
    drift: list[str] = []
    violations: list[str] = []
    coverage_budget = any(key.startswith("min-") for key in rules)
    coverage_configured = any(
        value is not None for value in (config.coverage_min, config.coverage_branches, config.coverage_changed_lines)
    ) or (ctx is not None and detect(PROVIDERS_BY_ID["coverage"], ctx, config).configured)
    if coverage_budget and not coverage_configured:
        violations.append("Coverage budgets require existing repository coverage configuration.")
    if coverage_budget and ctx is not None and coverage_configured:
        coverage = detect(PROVIDERS_BY_ID["coverage"], ctx, config)
        if not coverage.installed:
            violations.append("Coverage budgets require an installed or declared coverage provider.")
    executable_categories = {
        "tests",
        "coverage",
        "property-testing",
        "framework",
        "performance",
        "package-health",
        "interactions",
        "visual-regression",
        "runtime-accessibility",
        *(check.category for check in config.custom_checks),
        *(category for plugin in config.plugins for category in plugin.categories),
    }
    required = list(rules.get("required-categories", []))
    if coverage_budget:
        required.append("coverage")
    if "max-complexity" in rules:
        required.append("lint")
    if "max-wheel-size-mb" in rules:
        required.append("package-health")
    for category in dict.fromkeys(required):
        if config.mode(category) != "required":
            drift.append(f"{category} is {config.mode(category)}; policy requires required.")
        if category in executable_categories and config.mode(category) == "off":
            violations.append(f"{category} requires explicit repository authorization to enable execution.")
            continue
        config.category_modes[category] = "required"
        for scope, modes in config.scope_modes.items():
            if category in modes and modes[category] != "required":
                drift.append(f"{category}@{scope} is {modes[category]}; policy requires required.")
                if category in executable_categories and modes[category] == "off":
                    violations.append(
                        f"{category}@{scope} requires explicit repository authorization to enable execution."
                    )
                else:
                    modes[category] = "required"
    if any(config.mode("tests", scope) == "off" for scope in [None, *config.scope_modes]):
        if "property-testing" in required:
            violations.append("Required property-testing needs explicit permission to run tests.")
        if "coverage" in required:
            violations.append("Required coverage needs explicit permission to run tests.")
    threshold = rules.get("severity-threshold")
    if "max-complexity" in rules and (threshold is None or threshold == "error"):
        threshold = "warning"
    if threshold is not None and SEVERITY_ORDER[threshold] < SEVERITY_ORDER[config.severity_threshold]:
        drift.append(f"severity-threshold is {config.severity_threshold}; policy requires {threshold}.")
        config.severity_threshold = threshold
    effective: dict[str, Any] = {
        "required-categories": [category for category in CATEGORY_IDS if config.mode(category) == "required"],
        "severity-threshold": config.severity_threshold,
    }
    for key, (attribute, _, _) in LIMITS.items():
        if key not in rules:
            continue
        current = getattr(config, attribute)
        limit = rules[key]
        merged = limit if current is None else (max(current, limit) if key.startswith("min-") else min(current, limit))
        if merged != current:
            drift.append(f"{key} is {current}; policy requires {limit}.")
        if key == "max-wheel-size-mb" and not config.package_build:
            violations.append("max-wheel-size-mb requires explicit package.build = true.")
        elif not key.startswith("min-") or coverage_configured:
            setattr(config, attribute, merged)
        effective[key] = getattr(config, attribute)
    if "max-complexity" in rules:
        if "complexity" not in config.quality_tools:
            drift.append("Complexity analysis is not configured.")
            config.quality_tools.append("complexity")
        if "complexity" in config.disabled_providers:
            violations.append("Complexity provider is disabled.")
    if "max-wheel-size-mb" in rules and "package-artifacts" in config.disabled_providers:
        violations.append("Package artifacts provider is disabled.")
    if any(key.startswith("min-") for key in rules) and "coverage" in config.disabled_providers:
        violations.append("Coverage provider is disabled.")
    return {**metadata, "violations": violations, "drift": drift, "effective": effective}


def apply_policy(config: Config, path: Path, *, ctx: RepositoryContext | None = None) -> dict[str, Any]:
    """Apply stricter requirements to the effective config; return policy provenance and drift."""
    return _merge(config, *_read_policy(path), ctx)


def policy_report(path: Path, roots: list[Path]) -> dict[str, Any]:
    """Inventory configuration against one policy without running repository checks."""
    rules, metadata = _read_policy(path)
    repositories = []
    for root in roots:
        root = root.resolve()
        if not root.is_dir():
            raise ConfigError(f"Repository directory does not exist: {root}")
        ctx = detect_repository(root)
        for diagnostic in ctx.diagnostics:
            if diagnostic.startswith("pyproject.toml"):
                raise ConfigError(diagnostic)
        config = load_config(root, ctx.pyproject, [scope.path for scope in ctx.scopes])
        applied = _merge(config, rules, metadata, ctx)
        missing = run_audit(ctx, config).missing_required
        if len(ctx.scopes) > 1 or config.scope_modes:
            missing.extend(scope_report(ctx, config)["missingRequired"])
        violations = applied["violations"]
        drift = applied["drift"]
        repositories.append(
            {
                "root": str(root),
                "drift": drift,
                "violations": violations,
                "missingRequired": sorted(set(missing)),
                "effective": applied["effective"],
                "compliant": not (drift or violations or missing),
            }
        )
    return {
        "schemaVersion": 1,
        "policy": metadata,
        "evidenceKind": "configuration-inventory",
        "executed": False,
        "verified": False,
        "repositories": repositories,
        "compliant": all(repo["compliant"] for repo in repositories),
    }


def render_policy(report: dict[str, Any]) -> str:
    policy = report["policy"]
    lines = [
        f"# Organization policy: {policy['name']} ({policy['version']})",
        f"SHA256: {policy['sha256']}",
        "",
        "Configuration inventory only. No checks executed or verified.",
    ]
    for repo in report["repositories"]:
        lines.extend(["", f"## {repo['root']}", "Compliant" if repo["compliant"] else "Drift detected"])
        lines.extend(f"- {message}" for message in repo["drift"] + repo["violations"])
        lines.extend(f"- Missing required category: {category}" for category in repo["missingRequired"])
    return "\n".join(lines)
