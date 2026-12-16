"""Baseline files record reviewed findings so CI fails only on new ones."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pyrepnix.core.models import Finding, HealthResult
from pyrepnix.repository.files import write_atomic


class BaselineError(Exception):
    pass


def resolve_path(root: Path, file: str) -> Path:
    try:
        path = (root / file).resolve()
        path.relative_to(root.resolve())
    except (OSError, RuntimeError) as error:
        raise BaselineError(f"Cannot resolve baseline path {file}: {error}") from error
    except ValueError as error:
        raise BaselineError("Baseline path must stay inside the repository.") from error
    return path


def read_baseline(root: Path, file: str) -> set[str] | None:
    return _read(resolve_path(root, file))[1]


def _read(path: Path) -> tuple[bytes | None, set[str] | None]:
    """Keep the original bytes for the change check before replacing a baseline."""
    try:
        if path.exists() and not path.is_file():
            raise BaselineError(f"Baseline path is not a file: {path}")
        raw = path.read_bytes()
    except FileNotFoundError:
        return None, None
    except OSError as error:
        raise BaselineError(f"Cannot read baseline at {path}: {error}") from error
    try:
        data = json.loads(raw.decode("utf-8"))
        version = data.get("schemaVersion") if isinstance(data, dict) else None
        if type(version) is not int or version != 1 or not isinstance(data.get("entries"), list):
            raise ValueError("expected schemaVersion 1 with an entries list")
        fingerprints = set()
        for entry in data["entries"]:
            fingerprint = entry.get("fingerprint") if isinstance(entry, dict) else None
            if not isinstance(fingerprint, str) or not fingerprint:
                raise ValueError("each entry needs a non-empty string fingerprint")
            fingerprints.add(fingerprint)
        return raw, fingerprints
    except (ValueError, RecursionError) as error:
        raise BaselineError(f"Invalid baseline at {path}: {error}") from error


def _entry(finding: Finding) -> dict[str, Any]:
    entry: dict[str, Any] = {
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
    if any(result.status in ("error", "skipped") for result in results):
        raise BaselineError("Cannot write a baseline while one or more providers failed to complete.")
    path = resolve_path(root, file)
    old_bytes, fingerprints = _read(path)
    current = {f.fingerprint: _entry(f) for result in results for f in result.findings}
    if prune_only:
        existing = fingerprints or set()
        current = {fp: entry for fp, entry in current.items() if fp in existing}
    entries = sorted(
        current.values(), key=lambda e: (e["category"], e["provider"], e.get("file", ""), e["fingerprint"])
    )
    payload = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entries": entries,
    }
    problem = write_atomic(path, old_bytes, (json.dumps(payload, indent=2) + "\n").encode())
    if problem:
        raise BaselineError(problem)
    return len(entries)
