"""Baseline files record reviewed findings so CI fails only on new ones."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pyrepnix.core.models import HealthResult


class BaselineError(Exception):
    pass


def resolve_path(root: Path, file: str) -> Path:
    path = (root / file).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError as error:
        raise BaselineError("Baseline path must stay inside the repository.") from error
    return path


def read_baseline(root: Path, file: str) -> set[str] | None:
    path = resolve_path(root, file)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schemaVersion") != 1 or not isinstance(data.get("entries"), list):
            raise ValueError("expected schemaVersion 1 with an entries list")
        return {str(entry["fingerprint"]) for entry in data["entries"]}
    except (ValueError, KeyError, TypeError) as error:
        raise BaselineError(f"Invalid baseline at {file}: {error}") from error


def _entry(finding: Any) -> dict[str, Any]:
    entry = {
        "fingerprint": finding.fingerprint,
        "provider": finding.provider,
        "category": finding.category,
        "type": finding.type,
    }
    for key in ("scope", "file", "line"):
        value = getattr(finding, key)
        if value is not None:
            entry[key] = value
    return entry


def write_baseline(root: Path, file: str, results: list[HealthResult], prune_only: bool = False) -> int:
    if any(result.status == "error" for result in results):
        raise BaselineError("Cannot write a baseline while one or more providers failed to complete.")
    path = resolve_path(root, file)
    current = {f.fingerprint: _entry(f) for result in results for f in result.findings}
    if prune_only:
        existing = read_baseline(root, file) or set()
        current = {fp: entry for fp, entry in current.items() if fp in existing}
    entries = sorted(
        current.values(), key=lambda e: (e["category"], e["provider"], e.get("file", ""), e["fingerprint"])
    )
    payload = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entries": entries,
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return len(entries)
