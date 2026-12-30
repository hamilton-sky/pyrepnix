"""Shared parser helpers and fallback findings."""

from __future__ import annotations

import json
import re
from typing import Any

from pyrepnix.core.models import Finding

PATH_LINE = re.compile(r"^(?P<file>[^:\n]+?):(?P<line>\d+)(?::(?P<col>\d+))?:\s*(?P<rest>.*)$")


def _rel(path: str | None, root: str) -> str | None:
    if not path:
        return None
    path = path.replace("\\", "/")
    prefix = root.rstrip("/") + "/"
    if path.startswith(prefix):
        path = path[len(prefix) :]
    return path[2:] if path.startswith("./") else path


def _diagnostics(output: str) -> list[dict[str, Any]]:
    data = json.loads(output)
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise ValueError("expected a JSON list of diagnostics")
    return data


def generic_failure(provider: str, category: str, output: str, summary: str) -> list[Finding]:
    """One finding for a tool whose output pyrepnix does not parse in detail."""
    tail = "\n".join(line for line in output.strip().splitlines()[-12:])
    return [
        Finding(
            provider=provider,
            category=category,
            type="check-failed",
            severity="error",
            message=summary + (f"\n{tail}" if tail else ""),
            rule_id=f"{provider}/check-failed",
        )
    ]
