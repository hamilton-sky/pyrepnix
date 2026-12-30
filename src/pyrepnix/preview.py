"""Preview the same tasks that check will execute, without invoking any provider."""

from __future__ import annotations

import json
from collections.abc import Collection
from pathlib import Path
from typing import Any

from pyrepnix.check import Task, expanded_by
from pyrepnix.scheduler import dependency_plan, task_label

Key = tuple[str, str, bool]


def _history(path: Path) -> dict[Key, dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("expected a previous check JSON report")
    version = data.get("schemaVersion", 1)  # Legacy timing inputs may omit the version.
    if type(version) is not int or version != 1:
        raise ValueError("expected check report schemaVersion 1")
    estimates = {}
    for row in data["results"]:
        if not isinstance(row, dict) or row.get("status") not in ("pass", "fail", "warn"):
            continue
        ms = row.get("cachedDurationMs") if row.get("cacheHit") else row.get("durationMs")
        provider, scope = row.get("provider"), row.get("importSuite", row.get("scope", "."))
        if isinstance(provider, str) and isinstance(scope, str) and type(ms) is int and ms >= 0:
            estimates[provider, scope, bool(row.get("paths"))] = {**row, "durationMs": ms}
    return estimates


def preview(
    tasks: list[Task], missing: list[str], changed: Collection[str] | None, history: Path | None
) -> dict[str, Any]:
    estimates = _history(history) if history else {}
    schedule = dependency_plan(tasks)
    rows = []
    for index, task in enumerate(tasks):
        block = schedule.blocked.get(index)
        for part in task.parts:
            provider = part.provider.id if part.provider else part.id
            scope = part.scope or "."
            previous = estimates.get((provider, part.diagnostic.get("importSuite", scope), bool(part.paths)), {})
            details = dict(part.diagnostic)
            if "importSuite" in details and previous:
                if previous.get("paths") != part.paths or any(
                    details[key] != previous.get(key) for key in ("importCwd", "importPath")
                ):
                    previous = {}
                elif isinstance(previous.get("importFailures"), list):
                    details["previousFailures"] = [
                        g
                        for g in previous["importFailures"]
                        if isinstance(g, dict) and isinstance(g.get("files"), list) and "exception" in g
                    ]
            estimate = previous.get("durationMs")
            rows.append(
                {
                    **details,
                    "provider": provider,
                    "category": part.category,
                    "scope": scope,
                    "paths": part.paths,
                    "reason": part.skip or part.reason,
                    "configured": part.configured,
                    "available": not part.unavailable,
                    "unavailable": part.unavailable,
                    "skipped": bool(part.skip),
                    "exclusive": task.exclusive,
                    "dependsOn": list(part.depends_on),
                    "dependencyTasks": sorted({tasks[parent].id for parent in schedule.dependencies[index]}),
                    "transitiveDependencyTasks": sorted(
                        {task_label(tasks[parent]) for parent in schedule.transitive[index]}
                    ),
                    "dependencyCycle": sorted({task_label(tasks[parent]) for parent in schedule.cycles.get(index, ())}),
                    "blockedReason": block.reason if block else None,
                    "blockedKind": block.kind if block else None,
                    "blockedBy": list(block.by) if block else [],
                    "dependencyChains": [list(chain) for chain in block.chains] if block else [],
                    "estimatedDurationMs": 0 if part.skip else None if part.unavailable or block else estimate,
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
        if row["blockedReason"]:
            estimate = row["blockedReason"]
        paths = f" ({len(row['paths'])} files)" if row["paths"] else ""
        lines.append(f"  {row['provider']} [{row['scope']}]{paths}  {row['reason']}  {estimate}")
        if row["dependsOn"]:
            lines.append(f"    Depends on {', '.join(row['dependsOn'])}")
        if row["transitiveDependencyTasks"]:
            lines.append(f"    All prerequisites {', '.join(row['transitiveDependencyTasks'])}")
        if row["dependencyCycle"]:
            lines.append(f"    Cycle members {', '.join(row['dependencyCycle'])}")
        for chain in row["dependencyChains"]:
            lines.append(f"    Blocked chain {' -> '.join(chain)}")
        if "importSuite" in row:
            lines.append(f"    Suite {row['importSuite']}  cwd {row['importCwd']}  search {row['importPath']}")
            for folder, modules in row["candidatePaths"].items():
                lines.append(f"    Candidate {folder} for {', '.join(modules[:5])}")
            for group in row.get("previousFailures", []):
                module = f" ({group['module']})" if group.get("module") else ""
                lines.append(f"    Previous {group['exception']}{module} in {len(group['files'])} module(s)")
        if "probe" in row:
            lines.append(f"    {', '.join(row['platforms'])}  cwd {row['cwd']}  timeout {row['timeoutSeconds']}s")
    if plan["missingRequired"]:
        lines.append("Missing required checks: " + ", ".join(plan["missingRequired"]))
    if not plan["tasks"]:
        lines.append("No applicable checks.")
    return "\n".join(lines)
