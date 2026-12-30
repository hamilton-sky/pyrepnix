"""Normalize test failure and error diagnostics."""

from __future__ import annotations

import re

from pyrepnix.core.models import Finding
from pyrepnix.providers.normalizers.common import _rel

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
