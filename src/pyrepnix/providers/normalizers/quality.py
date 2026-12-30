"""Normalize type, lint, formatter, dead code, architecture and documentation diagnostics."""

from __future__ import annotations

import json
import re

from pyrepnix.core.models import Finding, Severity
from pyrepnix.providers.normalizers.common import _diagnostics, _rel


def ruff_check(output: str, root: str) -> list[Finding]:
    findings = []
    for item in _diagnostics(output):
        code = item.get("code") or "syntax-error"
        loc = item.get("location") or {}
        findings.append(
            Finding(
                provider="ruff",
                category="lint",
                type="lint-violation",
                severity="error" if code == "syntax-error" else "warning",
                message=f"{code}: {item.get('message', '')}",
                rule_id=f"ruff/{code}",
                file=_rel(item.get("filename"), root),
                line=loc.get("row"),
                column=loc.get("column"),
                documentation_url=item.get("url"),
                remediation="Run `ruff check --fix` for fixable rules, or fix the code by hand.",
            )
        )
    return findings


def reformat_lines(provider: str, output: str, patterns: str | tuple[str, ...], root: str, fix: str) -> list[Finding]:
    findings = []
    seen: set[str] = set()
    for pattern in (patterns,) if isinstance(patterns, str) else patterns:
        for match in re.finditer(pattern, output, re.MULTILINE | re.IGNORECASE):
            file = _rel(match.group("file").strip(), root) or ""
            if file in seen:
                continue
            seen.add(file)
            findings.append(_unformatted(provider, file, fix))
    return findings


def _unformatted(provider: str, file: str, fix: str) -> Finding:
    return Finding(
        provider=provider,
        category="format",
        type="unformatted-file",
        severity="warning",
        message=f"{file} is not formatted.",
        rule_id=f"{provider}/unformatted",
        file=file,
        remediation=f"Run `{fix}`.",
    )


MYPY = re.compile(
    r"^(?P<file>[^:\n]+?):(?P<line>\d+)(?::(?P<col>\d+))?: (?P<sev>error|warning|note): "
    r"(?P<msg>.*?)(?:\s+\[(?P<code>[a-z0-9-]+)\])?$"
)


def mypy(output: str, root: str) -> list[Finding]:
    findings = []
    for line in output.splitlines():
        match = MYPY.match(line.strip())
        if not match or match.group("sev") == "note":
            continue
        code = match.group("code") or "error"
        findings.append(
            Finding(
                provider="mypy",
                category="types",
                type="type-error",
                severity="error" if match.group("sev") == "error" else "warning",
                message=match.group("msg"),
                rule_id=f"mypy/{code}",
                file=_rel(match.group("file"), root),
                line=int(match.group("line")),
                column=int(match.group("col")) if match.group("col") else None,
                documentation_url="https://mypy.readthedocs.io/en/stable/error_code_list.html",
            )
        )
    return findings


def pyright(output: str, root: str) -> list[Finding]:
    data = json.loads(output)
    findings = []
    for diag in data.get("generalDiagnostics", []):
        severity = diag.get("severity", "error")
        if severity not in ("error", "warning"):
            continue
        start = (diag.get("range") or {}).get("start") or {}
        rule = diag.get("rule") or "error"
        findings.append(
            Finding(
                provider="pyright",
                category="types",
                type="type-error",
                severity="error" if severity == "error" else "warning",
                message=diag.get("message", "").split("\n")[0],
                rule_id=f"pyright/{rule}",
                file=_rel(diag.get("file"), root),
                line=start.get("line", -1) + 1 if "line" in start else None,
                column=start.get("character", -1) + 1 if "character" in start else None,
            )
        )
    return findings


FLAKE8 = re.compile(r"^(?P<file>[^:\n]+?):(?P<line>\d+):(?P<col>\d+): (?P<code>[A-Z]+\d+) (?P<msg>.*)$")


def flake8(output: str, root: str) -> list[Finding]:
    findings = []
    for line in output.splitlines():
        match = FLAKE8.match(line.strip())
        if match:
            code = match.group("code")
            findings.append(
                Finding(
                    provider="flake8",
                    category="lint",
                    type="lint-violation",
                    severity="error" if code.startswith(("E9", "F8")) else "warning",
                    message=f"{code}: {match.group('msg')}",
                    rule_id=f"flake8/{code}",
                    file=_rel(match.group("file"), root),
                    line=int(match.group("line")),
                    column=int(match.group("col")),
                )
            )
    return findings


PYLINT_SEVERITY: dict[str, Severity] = {
    "fatal": "error",
    "error": "error",
    "warning": "warning",
    "refactor": "info",
    "convention": "info",
    "info": "info",
}


def pylint(output: str, root: str) -> list[Finding]:
    findings = []
    for item in _diagnostics(output):
        symbol = item.get("symbol") or item.get("message-id") or "message"
        duplicate = symbol == "duplicate-code"
        findings.append(
            Finding(
                provider="pylint",
                category="duplication" if duplicate else "lint",
                type="duplicate-code" if duplicate else "lint-violation",
                severity="warning" if duplicate else PYLINT_SEVERITY.get(item.get("type", ""), "warning"),
                message=f"{item.get('message-id', '')} {symbol}: {item.get('message', '')}".strip(),
                rule_id=f"pylint/{symbol}",
                file=_rel(item.get("path"), root),
                line=item.get("line") or None,
                column=(item["column"] + 1) if isinstance(item.get("column"), int) else None,
                metadata={"fingerprint": item.get("message", "")[:200]} if duplicate else {},
            )
        )
    return findings


VULTURE = re.compile(
    r"^(?P<file>[^:\n]+?):(?P<line>\d+): (?P<msg>.*?)(?: \((?P<conf>\d+)% confidence(?:, \d+ lines?)?\))?$"
)


def vulture(output: str, root: str) -> list[Finding]:
    findings = []
    for line in output.splitlines():
        match = VULTURE.match(line.strip())
        if not match:
            continue
        msg = match.group("msg")
        kind = re.sub(r"[^a-z]+", "-", msg.split("'")[0].strip().lower()).strip("-") or "unused-code"
        findings.append(
            Finding(
                provider="vulture",
                category="dead-code",
                type=kind,
                severity="warning",
                message=msg + (f" ({match.group('conf')}% confidence)" if match.group("conf") else ""),
                rule_id=f"vulture/{kind}",
                file=_rel(match.group("file"), root),
                line=int(match.group("line")),
                remediation="Remove the code, or add it to a vulture whitelist if it is used dynamically.",
            )
        )
    return findings


def deptry(output: str, root: str) -> list[Finding]:
    findings = []
    for item in json.loads(output or "[]"):
        error = item.get("error") or {}
        loc = item.get("location") or {}
        code = error.get("code", "DEP")
        findings.append(
            Finding(
                provider="deptry",
                category="dead-code",
                type="dependency-issue",
                severity="warning",
                message=f"{code}: {error.get('message', item.get('module', ''))}",
                rule_id=f"deptry/{code}",
                file=_rel(loc.get("file"), root),
                line=loc.get("line"),
                column=loc.get("column"),
                metadata={"fingerprint": item.get("module", "")},
                documentation_url="https://deptry.com/rules-violations/",
            )
        )
    return findings


IMPORT_LINTER = re.compile(r"^(?P<name>.+?) (?P<state>KEPT|BROKEN)\s*$")


def import_linter(output: str, root: str) -> list[Finding]:
    findings = []
    for line in output.splitlines():
        match = IMPORT_LINTER.match(line.strip())
        if match and match.group("state") == "BROKEN":
            name = match.group("name")
            findings.append(
                Finding(
                    provider="import-linter",
                    category="architecture",
                    type="broken-contract",
                    severity="error",
                    message=f"Import contract broken: {name}",
                    rule_id="import-linter/broken-contract",
                    metadata={"fingerprint": name},
                    remediation="Run `lint-imports` to see the forbidden import chains.",
                )
            )
    return findings


CODESPELL = re.compile(r"^(?P<file>[^:\n]+?):(?P<line>\d+): (?P<word>\S+) ==> (?P<fix>.*)$")


def codespell(output: str, root: str) -> list[Finding]:
    findings = []
    for line in output.splitlines():
        match = CODESPELL.match(line.strip())
        if match:
            findings.append(
                Finding(
                    provider="codespell",
                    category="documentation",
                    type="misspelling",
                    severity="warning",
                    message=f"'{match.group('word')}' may be a misspelling of {match.group('fix')}",
                    rule_id="codespell/misspelling",
                    file=_rel(match.group("file"), root),
                    line=int(match.group("line")),
                    metadata={"fingerprint": match.group("word")},
                    remediation="Run `codespell -w` to fix, or add the word to the ignore list.",
                )
            )
    return findings
