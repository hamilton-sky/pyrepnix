"""Normalize GitHub Actions diagnostics."""

from __future__ import annotations

import json

from pyrepnix.core.models import Finding, Severity
from pyrepnix.providers.normalizers.common import _rel


def actionlint(output: str, root: str) -> list[Finding]:
    findings = []
    for item in json.loads(output or "[]") or []:
        kind = item.get("kind", "error")
        findings.append(
            Finding(
                provider="actionlint",
                category="ci",
                type="workflow-error",
                severity="error",
                message=item.get("message", ""),
                rule_id=f"actionlint/{kind}",
                file=_rel(item.get("filepath"), root),
                line=item.get("line"),
                column=item.get("column"),
            )
        )
    return findings


ZIZMOR_SEVERITY: dict[str, Severity] = {"High": "error", "Medium": "warning", "Low": "info", "Informational": "info"}


def zizmor(output: str, root: str) -> list[Finding]:
    findings = []
    for item in json.loads(output or "[]") or []:
        ident = item.get("ident", "finding")
        severity = ZIZMOR_SEVERITY.get(str((item.get("determinations") or {}).get("severity")), "warning")
        file = line = None
        for location in item.get("locations", []) or []:
            symbolic = location.get("symbolic") or {}
            key = symbolic.get("key") or {}
            local = key.get("Local") or {}
            file = local.get("given_path") or file
            point = (((location.get("concrete") or {}).get("location") or {}).get("start_point")) or {}
            if "row" in point:
                line = point["row"] + 1
            break
        findings.append(
            Finding(
                provider="zizmor",
                category="ci",
                type="workflow-security",
                severity=severity,
                message=f"{ident}: {item.get('desc', '')}",
                rule_id=f"zizmor/{ident}",
                file=_rel(file, root),
                line=line,
                documentation_url=item.get("url"),
            )
        )
    return findings
