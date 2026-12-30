from __future__ import annotations

from html.parser import HTMLParser

from pyrepnix.check import HealthRun
from pyrepnix.core.models import Finding, HealthResult
from pyrepnix.reporting.html_report import render_html
from pyrepnix.repository.detect import detect_repository


class Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


def test_html_report_escapes_and_redacts_provider_data(repo, monkeypatch):
    monkeypatch.setenv("MY_TOKEN", "test-secret-value")
    malicious = '<img src=x onerror="alert(1)">'
    finding = Finding(
        "ruff",
        "lint",
        malicious,
        "error",
        f"{malicious} token=test-secret-value",
        file=malicious,
        line=3,
        column=4,
        scope=malicious,
        remediation=malicious,
        documentation_url="javascript:alert(1)",
        baseline_state="new",
    )
    run = HealthRun(
        detect_repository(repo.root),
        [
            HealthResult("ruff", malicious, "lint", "fail", [finding], scope=malicious),
            HealthResult("pytest", "pytest", "tests", "error", message=malicious),
        ],
        2,
        new_findings=1,
        errors=1,
        missing_required=["lint@" + malicious],
        baseline_used=True,
    )
    output = render_html(run)
    parser = Elements()
    parser.feed(output)
    assert output.startswith("<!DOCTYPE html>")
    assert malicious not in output and "&lt;img" in output
    assert "test-secret-value" not in output and "[REDACTED]" in output
    assert "Remediation:" in output and "Incomplete results" in output
    assert "javascript:alert(1)" in output
    assert not any(tag in {"script", "img", "iframe", "link", "a"} for tag, _ in parser.elements)
    assert not any("href" in attrs or "src" in attrs or "onerror" in attrs for _, attrs in parser.elements)
    assert any(tag == "details" and "open" in attrs for tag, attrs in parser.elements)
    assert "@media print" in output


def test_html_report_only_new_preserves_summary(repo):
    existing = Finding("ruff", "lint", "old", "error", "reviewed finding", baseline_state="existing")
    new = Finding("ruff", "lint", "new", "warning", "fresh finding", baseline_state="new")
    run = HealthRun(
        detect_repository(repo.root),
        [HealthResult("ruff", "Ruff", "lint", "fail", [existing, new], scope="pkg/a")],
        1,
        new_findings=1,
        existing_findings=1,
        baseline_used=True,
    )
    full = render_html(run)
    filtered = render_html(run, only_new=True)
    assert "reviewed finding" in full
    assert "reviewed finding" not in filtered and "fresh finding" in filtered
    assert "In baseline</dt><dd>1" in filtered
    assert "Scope: pkg/a" in filtered
    assert "Exit code 1" in filtered
