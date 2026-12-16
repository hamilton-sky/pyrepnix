"""Preview the same tasks that check will execute, without invoking any provider."""

from __future__ import annotations

import json
from collections.abc import Collection
from pathlib import Path
from typing import Any

from pyrepnix.check import Task, expanded_by

Key = tuple[str, str, bool]


def durations(path: Path) -> dict[Key, int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("expected a previous check JSON report")
    estimates = {}
    for row in data["results"]:
        if not isinstance(row, dict) or row.get("status") not in ("pass", "fail", "warn"):
            continue
        ms = row.get("durationMs")
        provider, scope = row.get("provider"), row.get("scope", ".")
        if isinstance(provider, str) and isinstance(scope, str) and type(ms) is int and ms >= 0:
            estimates[provider, scope, bool(row.get("paths"))] = ms
    return estimates


def preview(
    tasks: list[Task], missing: list[str], changed: Collection[str] | None, history: Path | None
) -> dict[str, Any]:
    estimates = durations(history) if history else {}
    rows = []
    for task in tasks:
        for part in [task.tests, task] if task.tests else [task]:
            provider = part.provider.id if part.provider else part.id
            scope = part.scope or "."
            estimate = estimates.get((provider, scope, bool(part.paths)))
            rows.append(
                {
                    "provider": provider,
                    "category": part.category,
                    "scope": scope,
                    "paths": part.paths,
                    "reason": part.skip or part.reason,
                    "configured": part.configured,
                    "available": not part.unavailable,
                    "unavailable": part.unavailable,
                    "skipped": bool(part.skip),
                    "estimatedDurationMs": 0 if part.skip else None if part.unavailable else estimate,
                }
            )
    return {
        "schemaVersion": 1,
        "kind": "pyrepnix-check-plan",
        "expandedBy": expanded_by(changed),
        "missingRequired": missing,
        "tasks": rows,
    }


def render_preview(plan: dict[str, Any]) -> str:
    lines = ["pyrepnix check plan"]
    for row in plan["tasks"]:
        ms = row["estimatedDurationMs"]
        estimate = "time unknown" if ms is None else f"~{ms / 1000:.2f}s"
        if row["skipped"]:
            estimate = "skipped"
        elif row["unavailable"]:
            estimate = row["unavailable"]
        paths = f" ({len(row['paths'])} files)" if row["paths"] else ""
        lines.append(f"  {row['provider']} [{row['scope']}]{paths}  {row['reason']}  {estimate}")
    if plan["missingRequired"]:
        lines.append("Missing required checks: " + ", ".join(plan["missingRequired"]))
    if not plan["tasks"]:
        lines.append("No applicable checks.")
    return "\n".join(lines)
