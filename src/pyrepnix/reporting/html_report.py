"""Self-contained, offline HTML health reports."""

from __future__ import annotations

from collections import defaultdict
from html import escape

from pyrepnix.check import HealthRun
from pyrepnix.core.categories import category_label
from pyrepnix.core.models import Finding, HealthResult
from pyrepnix.core.redaction import redact_text

_STYLE = """
:root { color-scheme: light; font: 16px/1.55 system-ui, sans-serif;
  color: #17243a; background: #edf2f7; }
* { box-sizing: border-box; }
body { margin: 0; }
header { background: #142842; color: #fff; padding: 2rem max(1rem, calc((100% - 72rem)/2)); }
h1 { font-size: clamp(1.8rem, 4vw, 2.6rem); margin: .35rem 0; letter-spacing: -.03em; }
h2 { font-size: 1.35rem; margin: 0 0 1rem; }
h3 { font-size: 1.1rem; margin: 0; }
p { margin: .5rem 0; overflow-wrap: anywhere; }
.repository { color: #d4e4f5; font-family: monospace; }
main { max-width: 74rem; padding: 1.5rem 1rem 3rem; margin: auto; }
.cards { display: grid; gap: .75rem; grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr));
  margin: 0 0 1.5rem; }
.card, section { background: white; border: 1px solid #cbd5e1; border-radius: .75rem; padding: 1rem; }
.card dt { color: #475569; font-size: .9rem; }
.card dd { font-size: 1.65rem; font-weight: 700; margin: .25rem 0 0; }
section { margin-bottom: 1rem; }
.notice { border-left: .35rem solid #a13d27; }
.badge { display: inline-block; padding: .12rem .5rem; border-radius: .35rem;
  background: #e2e8f0; color: #334155; font-size: .8rem; font-weight: 600; }
.pass, .healthy { color: #14532d; background: #dcfce7; }
.error, .fail, .incomplete { color: #991b1b; background: #fee2e2; }
.warn, .warning, .findings { color: #854d0e; background: #fef3c7; }
.info { color: #1e40af; background: #dbeafe; }
details { border-top: 1px solid #d8e1eb; padding: .8rem 0; }
summary { cursor: pointer; overflow-wrap: anywhere; }
summary:focus-visible { outline: 3px solid #2563eb; outline-offset: 4px; }
.summary-meta { color: #475569; font-size: .9rem; }
.finding { border-left: 3px solid #cbd5e1; padding: .75rem; margin: .75rem 0;
  background: #f8fafc; border-radius: .25rem; overflow-wrap: anywhere; }
.location { color: #475569; font-size: .9rem; }
.message { white-space: pre-wrap; }
code { font-family: ui-monospace, monospace; overflow-wrap: anywhere; }
footer { color: #475569; font-size: .85rem; }
@media print {
  :root, header { background: white; color: black; }
  header { padding: 0; }
  .repository { color: black; }
  main { padding: 0; }
  section { border: 0; padding: .5rem 0; }
  .finding, .card { break-inside: avoid; }
  details:not([open]) > * { display: block; }
  summary { list-style: none; }
}
"""


def _text(value: object) -> str:
    return escape(redact_text(str(value)), quote=True)


def _card(label: str, count: object) -> str:
    return f'<div class="card"><dt>{_text(label)}</dt><dd>{_text(count)}</dd></div>'


def _badge(value: str) -> str:
    return f'<span class="badge {_text(value)}">{_text(value)}</span>'


def _finding(finding: Finding) -> str:
    parts = ['<article class="finding">', "<p>", _badge(finding.severity)]
    if finding.baseline_state == "existing":
        parts.append(' <span class="badge">baseline</span>')
    elif finding.baseline_state == "new":
        parts.append(' <span class="badge">new</span>')
    parts.append(f" <strong>{_text(finding.title or finding.rule_id or finding.type)}</strong></p>")
    if finding.file:
        location = finding.file
        if finding.line is not None:
            location += f":{finding.line}"
            if finding.column is not None:
                location += f":{finding.column}"
        parts.append(f'<p class="location"><code>{_text(location)}</code></p>')
    if finding.scope:
        parts.append(f'<p class="location">Scope: {_text(finding.scope)}</p>')
    parts.append(f'<p class="message">{_text(finding.message)}</p>')
    if finding.remediation:
        parts.append(f'<p class="message"><strong>Remediation:</strong> {_text(finding.remediation)}</p>')
    # Display URLs as text, so provider-controlled data can never initiate navigation.
    if finding.documentation_url:
        parts.append(f'<p class="message"><strong>Documentation:</strong> {_text(finding.documentation_url)}</p>')
    parts.append("</article>")
    return "".join(parts)


def _result(result: HealthResult, only_new: bool) -> str:
    findings = result.visible_findings(only_new)
    state = "incomplete" if result.incomplete else result.status
    opened = " open" if findings or result.incomplete else ""
    parts = [
        f"<details{opened}><summary><strong>{_text(result.name)}</strong> ",
        _badge(state),
        f' <span class="summary-meta">{_text(category_label(result.category))} · {len(findings)} findings',
    ]
    if result.duration_ms:
        parts.append(f" · {result.duration_ms / 1000:.2f}s")
    if result.cache_hit:
        parts.append(" · cached")
    parts.append("</span></summary>")
    if result.message:
        parts.append(f'<p class="message">{_text(result.message)}</p>')
    if result.reason and result.reason != result.message:
        parts.append(f'<p class="message">{_text(result.reason)}</p>')
    if result.test_counts:
        parts.append(f"<p>{_text(result.test_counts.summary())}</p>")
    if result.blocked_by:
        parts.append(f"<p>Blocked by: {_text(', '.join(result.blocked_by))}</p>")
    parts.extend(_finding(finding) for finding in findings)
    if not findings:
        parts.append("<p>No visible findings.</p>")
    parts.append("</details>")
    return "".join(parts)


def render_html(run: HealthRun, *, only_new: bool = False) -> str:
    """Render a complete check report without network requests or JavaScript."""
    by_scope: dict[str | None, list[HealthResult]] = defaultdict(list)
    for result in run.results:
        by_scope[result.scope].append(result)
    visible = [finding for result in run.results for finding in result.visible_findings(only_new)]
    incomplete = sum(result.incomplete for result in run.results)
    parts = [
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        "<title>pyrepnix health report</title>",
        f"<style>{_STYLE}</style></head><body><header>",
        "<h1>pyrepnix health report</h1>",
        f"<p>{_badge(run.status)} · Exit code {run.exit_code}</p>",
        f'<p class="repository">{_text(run.ctx.root)}</p>',
        '</header><main><h2>Run summary</h2><dl class="cards">',
        _card("Checks", len(run.results)),
        _card("Visible findings", len(visible)),
        _card("Incomplete checks", incomplete),
        _card("Missing required checks", len(run.missing_required)),
        _card("Error findings", sum(finding.severity == "error" for finding in visible)),
        _card("Warning findings", sum(finding.severity == "warning" for finding in visible)),
    ]
    if run.baseline_used:
        parts.extend(
            [
                _card("New findings", run.new_findings),
                _card("In baseline", run.existing_findings),
                _card("Resolved", run.resolved_findings if run.resolved_findings is not None else "Unknown"),
            ]
        )
    parts.append("</dl>")
    if only_new:
        parts.append("<p>Showing new findings only.</p>")
    if evidence := run.test_summary():
        parts.append(f"<p>{_text(evidence)}</p>")
    if run.missing_required or incomplete:
        parts.append('<section class="notice"><h2>Incomplete results</h2>')
        for entry in run.missing_required:
            category, _, missing_scope = entry.partition("@")
            where = f" in {missing_scope}" if missing_scope else ""
            parts.append(f"<p>{_text(category_label(category) + where)} is required but has no active provider.</p>")
        if incomplete:
            parts.append(f"<p>{incomplete} checks could not provide complete evidence. See check details below.</p>")
        parts.append("</section>")
    if not by_scope:
        parts.append("<p>No applicable health checks ran.</p>")
    for scope, results in by_scope.items():
        heading = f"Scope: {scope}" if scope else "Repository checks"
        parts.append(f"<section><h2>{_text(heading)}</h2>")
        parts.extend(_result(result, only_new) for result in results)
        parts.append("</section>")
    parts.append("<footer>Generated by pyrepnix</footer></main></body></html>")
    return "\n".join(parts) + "\n"
