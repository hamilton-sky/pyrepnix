"""Normalize dependency, code and secret scanning diagnostics."""

from __future__ import annotations

import json
from typing import Any

from pyrepnix.core.models import Finding, Severity
from pyrepnix.providers.normalizers.common import _rel


def pip_audit(output: str, root: str) -> list[Finding]:
    data: Any = json.loads(output or "{}")
    deps = data.get("dependencies", []) if isinstance(data, dict) else data
    findings = []
    for dep in deps:
        for vuln in dep.get("vulns", []) or []:
            fixes = ", ".join(vuln.get("fix_versions") or [])
            findings.append(
                Finding(
                    provider="pip-audit",
                    category="security",
                    type="vulnerable-dependency",
                    severity="error",
                    message=f"{dep.get('name')} {dep.get('version')} has {vuln.get('id')}"
                    + (f"; fixed in {fixes}" if fixes else "; no fix released yet"),
                    rule_id=f"pip-audit/{vuln.get('id')}",
                    metadata={"fingerprint": f"{dep.get('name')}@{dep.get('version')}"},
                    remediation=f"Upgrade {dep.get('name')} to {fixes}."
                    if fixes
                    else "Review the advisory and mitigate.",
                    documentation_url=f"https://osv.dev/vulnerability/{vuln.get('id')}",
                )
            )
    return findings


def osv_scanner(output: str, root: str) -> list[Finding]:
    data = json.loads(output or "{}")
    findings = []
    for result in data.get("results", []) or []:
        source = (result.get("source") or {}).get("path")
        for pkg in result.get("packages", []) or []:
            info = pkg.get("package") or {}
            for vuln in pkg.get("vulnerabilities", []) or []:
                findings.append(
                    Finding(
                        provider="osv-scanner",
                        category="security",
                        type="vulnerable-dependency",
                        severity="error",
                        message=f"{info.get('name')} {info.get('version')} has {vuln.get('id')}: "
                        f"{vuln.get('summary', '')}".strip(),
                        rule_id=f"osv-scanner/{vuln.get('id')}",
                        file=_rel(source, root),
                        metadata={"fingerprint": f"{info.get('name')}@{info.get('version')}"},
                        documentation_url=f"https://osv.dev/vulnerability/{vuln.get('id')}",
                    )
                )
    return findings


BANDIT_SEVERITY: dict[str, Severity] = {"HIGH": "error", "MEDIUM": "warning", "LOW": "info"}


def bandit(output: str, root: str) -> list[Finding]:
    data = json.loads(output or "{}")
    findings = []
    for item in data.get("results", []):
        test_id = item.get("test_id", "B000")
        findings.append(
            Finding(
                provider="bandit",
                category="code-security",
                type="security-issue",
                severity=BANDIT_SEVERITY.get(item.get("issue_severity", ""), "warning"),
                message=f"{test_id} {item.get('test_name', '')}: {item.get('issue_text', '')}",
                rule_id=f"bandit/{test_id}",
                file=_rel(item.get("filename"), root),
                line=item.get("line_number"),
                column=(item.get("col_offset") + 1) if isinstance(item.get("col_offset"), int) else None,
                documentation_url=item.get("more_info"),
            )
        )
    return findings


SEMGREP_SEVERITY: dict[str, Severity] = {"ERROR": "error", "WARNING": "warning", "INFO": "info"}


def semgrep(output: str, root: str) -> list[Finding]:
    data = json.loads(output or "{}")
    findings = []
    for item in data.get("results", []):
        extra = item.get("extra") or {}
        start = item.get("start") or {}
        findings.append(
            Finding(
                provider="semgrep",
                category="code-security",
                type="security-issue",
                severity=SEMGREP_SEVERITY.get(str(extra.get("severity", "")).upper(), "warning"),
                message=f"{item.get('check_id')}: {extra.get('message', '')}",
                rule_id=f"semgrep/{item.get('check_id')}",
                file=_rel(item.get("path"), root),
                line=start.get("line"),
                column=start.get("col"),
            )
        )
    return findings


def gitleaks(output: str, root: str) -> list[Finding]:
    findings = []
    for item in json.loads(output or "[]") or []:
        rule = item.get("RuleID", "secret")
        findings.append(
            Finding(
                provider="gitleaks",
                category="secrets",
                type="secret",
                severity="error",
                message=f"{rule}: {item.get('Description', 'possible secret')}",
                rule_id=f"gitleaks/{rule}",
                file=_rel(item.get("File"), root),
                line=item.get("StartLine"),
                metadata={"fingerprint": item.get("Fingerprint", "")},
                remediation="Rotate the credential, then remove it from the repository history.",
            )
        )
    return findings
