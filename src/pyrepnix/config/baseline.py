"""Baseline files record reviewed findings so CI fails only on new ones."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pyrepnix.core.models import TEST_CATEGORIES, Finding, HealthResult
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
    entries = read_baseline_entries(root, file)
    return set(entries) if entries is not None else None


def read_baseline_entries(root: Path, file: str) -> dict[str, dict[str, Any]] | None:
    return _read(resolve_path(root, file))[1]


def _read(path: Path) -> tuple[bytes | None, dict[str, dict[str, Any]] | None]:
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
        entries = {}
        for entry in data["entries"]:
            fingerprint = entry.get("fingerprint") if isinstance(entry, dict) else None
            if not isinstance(fingerprint, str) or not fingerprint:
                raise ValueError("each entry needs a non-empty string fingerprint")
            if fingerprint in entries:
                raise ValueError("duplicate baseline fingerprint")
            for field in ("provider", "category", "type", "scope", "file"):
                if field in entry and not isinstance(entry[field], str):
                    raise ValueError(f"expected a string for {field}")
            if "plugin" in entry and type(entry["plugin"]) is not bool:
                raise ValueError("expected a boolean plugin marker")
            if "line" in entry and type(entry["line"]) is not int:
                raise ValueError("expected an integer line number")
            entries[fingerprint] = entry
        return raw, entries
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


def matches_test_result(result: HealthResult, provider: str, scope: str | None) -> bool:
    return (
        result.provider == provider
        and result.category in TEST_CATEGORIES
        and ((result.scope or ".") == (scope or ".") or (result.scope is None and provider != "pytest"))
    )


def missing_baseline_checks(
    entries: dict[str, dict[str, Any]], results: list[HealthResult]
) -> list[tuple[str, str, str | None]]:
    """Do not resolve findings by omitting a test runner, plugin or opt-in regression provider."""
    missing: set[tuple[str, str, str | None]] = set()
    observed = {finding.fingerprint for result in results for finding in result.findings}
    for fingerprint, entry in entries.items():
        if fingerprint in observed:
            continue
        provider, category, scope = entry.get("provider"), entry.get("category"), entry.get("scope")
        if not isinstance(provider, str) or not isinstance(category, str):
            continue
        if entry.get("plugin") is True or provider in ("api-compatibility", "performance"):
            if not any(
                r.provider == provider and (not entry.get("plugin") or r.diagnostic.get("plugin")) for r in results
            ):
                missing.add((provider, category, None))
            continue
        if category not in TEST_CATEGORIES:
            continue
        if scope is not None and not isinstance(scope, str):
            continue
        if any(
            matches_test_result(r, provider, scope) and (provider != "pytest" or r.test_evidence != "unknown")
            for r in results
        ):
            continue
        missing.add((provider, category, scope))
    return sorted(missing, key=lambda key: (key[0], key[1], key[2] or ""))


def write_baseline(root: Path, file: str, results: list[HealthResult], prune_only: bool = False) -> int:
    if any(result.cache_hit for result in results):
        raise BaselineError("Cannot write a baseline with cached results. Run all checks without --cache.")
    if any(result.incomplete or result.status == "skipped" for result in results):
        raise BaselineError("Cannot write a baseline while one or more providers failed to complete.")
    path = resolve_path(root, file)
    old_bytes, entries = _read(path)
    if missing := missing_baseline_checks(entries or {}, results):
        checks = ", ".join(provider + (f"@{scope}" if scope else "") for provider, _, scope in missing)
        raise BaselineError(f"Cannot write a baseline without complete evidence for previous providers: {checks}.")
    current = {}
    for result in results:
        for finding in result.findings:
            entry = _entry(finding)
            if result.diagnostic.get("plugin"):
                entry["plugin"] = True
            current[finding.fingerprint] = entry
    if prune_only:
        existing = entries or {}
        current = {fp: entry for fp, entry in current.items() if fp in existing}
    sorted_entries = sorted(
        current.values(), key=lambda e: (e["category"], e["provider"], e.get("file", ""), e["fingerprint"])
    )
    payload = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "entries": sorted_entries,
    }
    problem = write_atomic(path, old_bytes, (json.dumps(payload, indent=2) + "\n").encode())
    if problem:
        raise BaselineError(problem)
    return len(sorted_entries)
