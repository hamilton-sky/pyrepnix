"""Parse and validate one immutable snapshot of an organization policy."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from pyrepnix.config.settings import ConfigError
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.models import SEVERITY_ORDER
from pyrepnix.repository.toml import TOMLDecodeError, loads_toml

LIMITS = {
    "min-lines": ("coverage_min", 0, 100),
    "min-branches": ("coverage_branches", 0, 100),
    "min-changed-lines": ("coverage_changed_lines", 0, 100),
    "max-complexity": ("max_complexity", 1, 1e12),
    "max-wheel-size-mb": ("max_wheel_size_mb", 0, 1e12),
}


def parse_policy(
    path: Path,
    content: bytes,
    *,
    identity: tuple[str, str] | None = None,
    digest: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    actual_digest = hashlib.sha256(content).hexdigest()
    if digest is not None and actual_digest != digest:
        raise ConfigError("Registry policy SHA256 does not match the pinned digest.")
    try:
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
    if identity is not None and (rules["name"], rules["version"]) != identity:
        raise ConfigError("Registry policy declared name or version does not match its registry path.")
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
        "sha256": actual_digest,
    }
    return rules, metadata
