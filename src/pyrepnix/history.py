"""Opt-in local summaries of full checks. Never persist raw findings or command output."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pyrepnix.check import HealthRun
from pyrepnix.config.settings import Config

Row = dict[str, Any]
MAX_RUNS = 200


def location(root: Path) -> Path:
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    if not state.is_absolute():
        raise ValueError("XDG_STATE_HOME must be an absolute directory")
    key = hashlib.sha256(os.fsencode(os.path.normcase(root.resolve()))).hexdigest()
    return state / "pyrepnix" / "history" / f"{key}.sqlite3"


def summarize(run: HealthRun, config: Config) -> Row:
    rows = [
        {
            "provider": r.provider,
            "scope": r.scope or ".",
            "category": r.category,
            "status": r.status,
            "durationMs": r.duration_ms,
            "findings": len(r.findings),
            "new": sum(f.baseline_state == "new" for f in r.findings),
            "cached": r.cache_hit,
        }
        for r in run.results
    ]
    # A multi-category provider reports its first category. Account for changes to
    # secondary categories and severity policy before displaying a trend.
    policy = [
        config.organization_policy.get("sha256"),
        config.browser_suites,
        config.browser_engine,
        config.category_modes,
        config.scope_modes,
        config.severity_threshold,
        config.baseline_fail_on,
        run.baseline_used,
        [(p.id, p.categories) for p in config.plugins],
    ]
    return {
        "policy": hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest(),
        "recordedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "revision": run.repository_state.get("revision"),
        "dirty": run.repository_state.get("dirty"),
        "status": run.status,
        "findings": len(run.findings),
        "new": run.new_findings,
        "errors": run.errors,
        "missingRequired": run.missing_required,
        "durationMs": run.duration_ms,
        "testEvidence": run.test_evidence,
        "testCounts": run.test_counts,
        "results": rows,
    }


def record(root: Path, summary: Row) -> None:
    path = location(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("refusing to write history through a symlink")
    db = sqlite3.connect(path)
    try:
        with db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, summary TEXT NOT NULL)")
            db.execute("INSERT INTO runs(summary) VALUES (?)", (json.dumps(summary),))
            db.execute("DELETE FROM runs WHERE id <= (SELECT MAX(id) FROM runs) - ?", (MAX_RUNS,))
    finally:
        db.close()


def read(root: Path, limit: int) -> list[Row]:
    if not 1 <= limit <= MAX_RUNS:
        raise ValueError(f"limit must be between 1 and {MAX_RUNS}")
    path = location(root)
    if not path.exists():
        return []
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute("SELECT summary FROM runs ORDER BY id DESC LIMIT ?", (limit,))
        return [json.loads(text) for (text,) in rows]
    finally:
        db.close()


def trend(runs: list[Row]) -> Row:
    """Compare adjacent complete checks only when the selected providers and scopes agree."""

    def selection(row: Row) -> set[tuple[str, str, str]]:
        return {(r["category"], r["scope"], r["provider"]) for r in row["results"]}

    deltas = None
    if len(runs) >= 2:
        now, before = runs[:2]
        if (
            "error" not in (now["status"], before["status"])
            and selection(now) == selection(before)
            and now["policy"] == before["policy"]
        ):
            deltas = {key: now[key] - before[key] for key in ("findings", "new", "durationMs")}
    return {
        "schemaVersion": 1,
        "runs": runs,
        "delta": deltas,
        "healthy": sum(row["status"] == "healthy" for row in runs),
        "incomplete": sum(row["status"] == "error" for row in runs),
    }


def safe(value: object) -> str:
    return "".join(c if c.isprintable() else "?" for c in str(value))


def render(runs: list[Row]) -> str:
    if not runs:
        return "No recorded checks. Run pyrepnix check --record to save a full check."
    report = trend(runs)
    lines = [
        f"{len(runs)} checks   {report['healthy']} healthy   {report['incomplete']} incomplete",
        "UTC                Revision   Status     Findings   New   Errors    Time",
    ]
    for row in runs:
        revision = (row["revision"] or "-")[:8] + ("*" if row["dirty"] else "")
        lines.append(
            f"{row['recordedAt'][:16].replace('T', ' ')}   {revision:<10} {row['status']:<10}"
            f"{row['findings']:>8} {row['new']:>5} {row['errors'] + len(row['missingRequired']):>8}"
            f" {row['durationMs'] / 1000:>7.2f}s"
        )
    if delta := report["delta"]:
        lines.append(
            f"Change   {delta['findings']:+} findings   {delta['new']:+} new   {delta['durationMs'] / 1000:+.2f}s"
        )
    elif len(runs) > 1:
        lines.append("Latest checks are incomplete or cover different providers, scopes or policies.")
    return "\n".join(safe(line) for line in lines)
