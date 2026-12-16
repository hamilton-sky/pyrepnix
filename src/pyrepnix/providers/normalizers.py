"""Turn each tool's output into pyrepnix findings.

Every parser is defensive: unexpected output becomes a single check error instead of a crash.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pyrepnix.core.models import Finding, Severity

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


PYTEST_FAIL = re.compile(r"^(?P<kind>FAILED|ERROR) (?P<node>\S+)(?: - (?P<msg>.*))?$")


def pytest(output: str, root: str) -> list[Finding]:
    findings = []
    for line in output.splitlines():
        match = PYTEST_FAIL.match(line.strip())
        if not match:
            continue
        node = match.group("node")
        file = node.split("::", 1)[0]
        findings.append(
            Finding(
                provider="pytest",
                category="tests",
                type="test-failure" if match.group("kind") == "FAILED" else "test-error",
                severity="error",
                message=f"{node}: {match.group('msg') or match.group('kind').lower()}",
                rule_id="pytest/failure",
                file=_rel(file, root),
                metadata={"fingerprint": node},
                remediation=f"Run `pytest {node}` to reproduce.",
            )
        )
    return findings


UNITTEST_HEADER = re.compile(r"^(?P<kind>FAIL|ERROR): (?P<test>\S+) \((?P<where>[^)]+)\)")


def unittest(output: str, root: str) -> list[Finding]:
    """Read `python -m unittest` stderr: one finding per FAIL/ERROR block, with its last traceback line."""
    findings = []
    blocks = re.split(r"^={50,}$", output, flags=re.MULTILINE)
    for block in blocks:
        lines = [line for line in block.strip().splitlines()]
        if not lines:
            continue
        match = UNITTEST_HEADER.match(lines[0].strip())
        if not match:
            continue
        test, where = match.group("test"), match.group("where")
        node = where if where.endswith(f".{test}") else f"{where}.{test}"
        body = [line for line in lines[1:] if line.strip() and not re.match(r"^-{50,}$", line)]
        body = [line for line in body if not re.match(r"^(Ran \d+ tests?|FAILED \(|OK$)", line.strip())]
        detail = body[-1].strip() if body else match.group("kind").lower()
        prefix = root.rstrip("/") + "/"
        files = [
            (f, n)
            for f, n in re.findall(r'File "([^"]+)", line (\d+)', block)
            if f.replace("\\", "/").startswith(prefix) or not re.match(r"^([A-Za-z]:)?[/\\]", f)
        ]
        file, line_no = (files[-1][0], int(files[-1][1])) if files else (None, None)
        findings.append(
            Finding(
                provider="unittest",
                category="tests",
                type="test-failure" if match.group("kind") == "FAIL" else "test-error",
                severity="error",
                message=f"{node}: {detail}",
                rule_id="unittest/failure",
                file=_rel(file, root) if file else None,
                line=line_no,
                metadata={"fingerprint": node},
                remediation=f"Run `python -m unittest {node}` to reproduce.",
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
