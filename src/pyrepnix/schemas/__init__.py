"""Bundled JSON Schema contracts for versioned pyrepnix output."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Any, cast

_SCHEMAS = (
    "api-snapshot",
    "audit",
    "baseline",
    "check",
    "check-plan",
    "ci-timing",
    "history",
    "organization-policy",
    "scope-report",
    "setup-plan",
)


def list_schemas() -> tuple[str, ...]:
    """Return the canonical names of bundled schemas in alphabetical order."""
    return _SCHEMAS


def get_schema(name: str) -> dict[str, Any]:
    """Load an independent copy of a schema by its public name."""
    if name == "plan":
        name = "check-plan"
    if name not in _SCHEMAS:
        raise ValueError(f"Unknown schema {name!r}. Available schemas: {', '.join(_SCHEMAS)}")
    resource = files(__package__).joinpath(f"{name}.json")
    return cast(dict[str, Any], json.loads(resource.read_text(encoding="utf-8")))
