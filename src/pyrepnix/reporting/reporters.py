"""Human and machine-readable output for audit and check."""

from __future__ import annotations

import json
from collections import defaultdict

from pyrepnix.audit import AuditReport
from pyrepnix.check import HealthRun
from pyrepnix.core.categories import category_label
from pyrepnix.core.models import Finding, HealthResult
from pyrepnix.core.redaction import redact_data, redact_text
from pyrepnix.reporting.terminal import Painter
from pyrepnix.setup import SetupPlan

COVERAGE_MARK = {
    "covered": ("✔", "green"),
    "partial": ("◐", "yellow"),
    "missing": ("✘", "red"),
    "not-applicable": ("·", "dim"),
    "off": ("○", "dim"),
}
STATUS_MARK = {
    "pass": ("✔", "green"),
    "warn": ("!", "yellow"),
    "fail": ("✘", "red"),
    "error": ("✘", "red"),
    "skipped": ("·", "dim"),
}


# --- audit -----------------------------------------------------------------------------------


def render_audit(report: AuditReport, paint: Painter, details: bool = False) -> str:
    ctx = report.ctx
    lines = [
        paint("pyrepnix audit", "bold") + paint(f"  {ctx.root}", "dim"),
        f"Environment: {ctx.env_manager} ({ctx.env_manager_evidence})",
        f"Roles: {', '.join(ctx.roles)}"
        + (f"   Frameworks: {', '.join(ctx.frameworks)}" if ctx.frameworks else "")
        + f"   Python files: {len(ctx.source_files)} source, {len(ctx.test_files)} test"
        + ("   CI: GitHub Actions" if ctx.has_ci else ""),
        "Scopes: " + ", ".join(f"{s.path} ({s.name})" for s in ctx.scopes),
    ]
    for diagnostic in ctx.diagnostics:
        lines.append(paint(f"warning: {diagnostic}", "yellow"))
    lines.append("")
    for cat in report.categories:
        if cat.coverage == "not-applicable" and not details:
            continue
        mark, color = COVERAGE_MARK[cat.coverage]
        if cat.coverage == "missing" and cat.mode != "required":
            mark, color = "○", "dim"
        active = [s.provider.name for s in cat.providers if s.detection.active and cat.mode != "off"]
        label = f"{category_label(cat.category):<26}"
        suffix = ", ".join(active) if active else cat.coverage.replace("-", " ")
        required = paint(" (required)", "bold") if cat.mode == "required" else ""
        lines.append(f"  {paint(mark, color)} {label}{paint(suffix, color if not active else 'dim')}{required}")
        if details:
            for status in cat.providers:
                lines.append(paint(f"      {status.provider.name}: {status.state}", "dim"))
                for item in status.detection.evidence:
                    lines.append(paint(f"        - {item}", "dim"))
    recs = report.recommendations
    if recs:
        lines += ["", paint("Recommended next steps", "bold")]
        if not details:
            baseline = [rec.provider for rec in recs if rec.priority == "baseline"]
            if baseline:
                lines.append("  Suggested tools: " + ", ".join(baseline))
                lines.append("  Preview changes with `pyrepnix setup --plan`.")
            lines.append("  Run `pyrepnix audit --details` for all recommendations and install commands.")
        else:
            for rec in recs:
                lines.append(f"  [{rec.priority}] {category_label(rec.category)}: {rec.provider}. {rec.reason}")
                for step in rec.install:
                    lines.append(paint(f"      {step}", "cyan"))
    elif not report.missing_required:
        lines += ["", paint("Every applicable category is covered.", "green")]
    if report.missing_required:
        lines += [
            "",
            paint("Required categories without an active provider: " + ", ".join(report.missing_required), "red"),
        ]
    lines += ["", paint("Run `pyrepnix check` to run the active checks.", "dim")]
    return redact_text("\n".join(lines))


def render_audit_markdown(report: AuditReport) -> str:
    lines = ["# pyrepnix audit", "", "| Category | Coverage | Active providers |", "| --- | --- | --- |"]
    for cat in report.categories:
        if cat.coverage == "not-applicable":
            continue
        active = ", ".join(s.provider.name for s in cat.providers if s.detection.active and cat.mode != "off") or "—"
        lines.append(f"| {category_label(cat.category)} | {cat.coverage} | {active} |")
    if report.recommendations:
        lines += ["", "## Recommendations", ""]
        for rec in report.recommendations:
            install = f" (`{rec.install[0]}`)" if rec.install else ""
            lines.append(
                f"- **{category_label(rec.category)}** [{rec.priority}]: {rec.provider}{install}. {rec.reason}"
            )
    return redact_text("\n".join(lines)) + "\n"


# --- check -----------------------------------------------------------------------------------


def _location(f: Finding) -> str:
    if not f.file:
        return ""
    return f.file + (f":{f.line}" if f.line else "") + (f":{f.column}" if f.line and f.column else "")


def _missing_messages(run: HealthRun) -> list[str]:
    messages = []
    for entry in run.missing_required:
        category, _, scope = entry.partition("@")
        where = f" in {scope}" if scope else ""
        messages.append(
            f"{category_label(category)} is required{where} but has no active provider. Run `pyrepnix audit`."
        )
    return messages


def render_check(run: HealthRun, paint: Painter, details: bool = False, only_new: bool = False) -> str:
    lines = [paint("pyrepnix check", "bold") + paint(f"  {run.ctx.root}", "dim"), ""]
    if not run.results and not run.missing_required:
        lines.append(paint("No applicable health checks ran. Run `pyrepnix audit` to see what is missing.", "yellow"))
        return redact_text("\n".join(lines))
    by_category: dict[str, list[HealthResult]] = defaultdict(list)
    for result in run.results:
        by_category[result.category].append(result)
    for category, results in by_category.items():
        lines.append(paint(category_label(category), "bold"))
        for result in results:
            mark, color = STATUS_MARK[result.status]
            findings = result.visible_findings(only_new)
            count = f"{len(findings)} finding{'s' if len(findings) != 1 else ''}" if findings else result.status
            if result.status == "error":
                count = "incomplete" if result.executed else "could not run"
            elif result.findings and all(f.baseline_state == "existing" for f in result.findings):
                if run.exit_code == 0:
                    mark, color = "·", "dim"
                count = "no new findings" if only_new else f"{len(findings)} in baseline"
            timing = paint(f" {result.duration_ms / 1000:.1f}s", "dim") if result.duration_ms else ""
            if result.cache_hit:
                timing = paint(" cached", "cyan")
            name = f"{result.name} [{result.scope}]" if result.scope else result.name
            lines.append(f"  {paint(mark, color)} {name:<21} {count}{timing}")
            if result.test_counts:
                lines.append(f"      {result.test_counts.summary()}")
            if result.message:
                for msg_line in redact_text(result.message).splitlines()[: 20 if details else 4]:
                    lines.append(paint(f"      {msg_line}", "yellow" if result.status != "error" else "red"))
            if result.provider == "isolated-imports":
                for group in result.import_failures(only_new):
                    cause = group["exception"] + (f" ({group['module']})" if group["module"] else "")
                    lines.append(f"      {cause} in {len(group['files'])} module(s)")
                    if group["candidatePaths"]:
                        lines.append("        Candidate search paths: " + ", ".join(group["candidatePaths"]))
            if not details and findings:
                preview = next((f for f in findings if f.baseline_state != "existing"), findings[0])
                if preview.baseline_state != "existing" or run.exit_code == 1:
                    loc = _location(preview)
                    message = (redact_text(preview.message).splitlines() or [""])[0]
                    if len(message) > 120 and result.provider != "isolated-imports":
                        message = message[:119] + "…"
                    lines.append(f"      {loc + '  ' if loc else ''}{message}")
            if details:
                for finding in findings[:200]:
                    sev_color = {"error": "red", "warning": "yellow", "info": "blue"}[finding.severity]
                    loc = _location(finding)
                    if finding.scope:
                        loc += f" [{finding.scope}]"
                    state = paint(" (baseline)", "dim") if finding.baseline_state == "existing" else ""
                    first, *rest = redact_text(finding.message).splitlines() or [""]
                    lines.append(f"      {paint(finding.severity, sev_color)} {loc + ' ' if loc else ''}{first}{state}")
                    for extra in rest[:12]:
                        lines.append(paint(f"          {extra}", "dim"))
                    if finding.remediation:
                        lines.append(paint(f"          → {finding.remediation}", "dim"))
                if len(findings) > 200:
                    lines.append(paint(f"      … {len(findings) - 200} more (use --format json)", "dim"))
        lines.append("")
    for message in _missing_messages(run):
        lines.append(paint(f"✘ {message}", "red"))
    total = len(run.findings)
    summary = f"{total} finding{'s' if total != 1 else ''}"
    if run.baseline_used:
        summary += f" ({run.new_findings} new, {run.existing_findings} in baseline"
        if run.resolved_findings is not None:
            summary += f", {run.resolved_findings} resolved"
        summary += ")"
    if run.errors:
        summary += f", {run.errors} check error{'s' if run.errors != 1 else ''}"
    if run.missing_required:
        missing = len(run.missing_required)
        summary += f", {missing} required check{'s' if missing != 1 else ''} missing"
    if evidence := run.test_summary():
        summary += f", {evidence}"
    color = {"healthy": "green", "findings": "yellow", "error": "red"}[run.status]
    lines.append(paint(f"Result: {run.status} — {summary}", "bold", color))
    if not details and (run.new_findings or (run.exit_code == 1 and not only_new)):
        lines.append(paint("Run `pyrepnix check --details` for more findings and suggested fixes.", "dim"))
    return redact_text("\n".join(lines))


def render_setup_plan(plan: SetupPlan, paint: Painter) -> str:
    lines = [paint("pyrepnix setup plan", "bold") + paint(f"  {plan.root}", "dim")]
    lines.append(f"Environment: {plan.env_manager}")
    if plan.packages:
        lines.append(f"Packages: {', '.join(plan.packages)}")
        if plan.install_argv:
            lines.append(f"Install: {' '.join(plan.install_argv)}")
        elif plan.install_manual:
            lines.append(f"Install (manual): {plan.install_manual}")
    if plan.sections:
        lines.append("Sections to add to pyproject.toml:")
        for section in plan.sections:
            lines.extend(f"  {line}" for line in section.text.splitlines())
    if plan.workflow_text:
        lines.append("Workflow to create at .github/workflows/pyrepnix.yml:")
        lines.extend(f"  {line}" for line in plan.workflow_text.splitlines())
    if plan.manual:
        lines.append("Manual steps:")
        lines.extend(f"  - {item}" for item in plan.manual)
    if plan.conflicts:
        lines.append(paint("Conflicts:", "red"))
        for conflict in plan.conflicts:
            names = " / ".join(conflict["providers"])
            lines.append(paint(f"  - {names + ': ' if names else ''}{conflict['reason']}", "red"))
    if plan.nothing_to_add and not plan.manual:
        lines.append(paint("Nothing left to add.", "green"))
    return redact_text("\n".join(lines))


def render_json(data: object) -> str:
    return json.dumps(redact_data(data), indent=2, ensure_ascii=False)


def _rule_id(f: Finding) -> str:
    return f.rule_id or f"{f.provider}/{f.type}"


def render_sarif(run: HealthRun, only_new: bool = False) -> str:
    from pyrepnix import __version__

    findings = [f for result in run.results for f in result.visible_findings(only_new)]
    rules: dict[str, dict[str, object]] = {}
    for f in findings:
        rule: dict[str, object] = {
            "id": _rule_id(f),
            "name": f.title or f.type,
            "shortDescription": {"text": f.title or f.type},
        }
        if f.documentation_url:
            rule["helpUri"] = f.documentation_url
        rules.setdefault(_rule_id(f), rule)
    results = []
    for f in findings:
        item: dict[str, object] = {
            "ruleId": _rule_id(f),
            "level": {"error": "error", "warning": "warning"}.get(f.severity, "note"),
            "message": {"text": f.message},
            "baselineState": "unchanged" if f.baseline_state == "existing" else "new",
            "partialFingerprints": {"pyrepnixFingerprint": f.fingerprint},
        }
        if f.file:
            physical: dict[str, object] = {"artifactLocation": {"uri": f.file}}
            if f.line:
                region: dict[str, int] = {"startLine": f.line}
                if f.column:
                    region["startColumn"] = f.column
                physical["region"] = region
            item["locations"] = [{"physicalLocation": physical}]
        if f.scope:
            item["properties"] = {"scope": f.scope}
        results.append(item)
    sarif = {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "pyrepnix",
                        "version": __version__,
                        "informationUri": "https://github.com/hamilton-sky/pyrepnix",
                        "rules": list(rules.values()),
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(redact_data(sarif), indent=2, ensure_ascii=False)


def _with_scope(category: str, scope: str | None) -> str:
    return f"{category}, {scope}" if scope else category


def _escape_data(value: str) -> str:
    return redact_text(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_prop(value: str) -> str:
    # GitHub splits workflow-command properties on commas, so a comma inside a value must be %2C.
    return _escape_data(value).replace(":", "%3A").replace(",", "%2C")


def render_github(run: HealthRun, only_new: bool = False) -> str:
    lines = [f"::error title=Missing required check::{_escape_data(message)}" for message in _missing_messages(run)]
    for result in run.results:
        if result.status == "error":
            title = _escape_prop(f"{result.name} ({_with_scope(result.category, result.scope)})")
            lines.append(
                f"::error title={title}::{_escape_data(result.message or result.name + ' could not complete.')}"
            )
        for f in result.visible_findings(only_new):
            level = "error" if f.severity == "error" else "warning" if f.severity == "warning" else "notice"
            title = f"{f.provider} ({_with_scope(f.category, f.scope)})"
            props = [("file", f.file), ("line", f.line), ("col", f.column), ("title", title)]
            text = ",".join(f"{k}={_escape_prop(str(v))}" for k, v in props if v not in (None, ""))
            lines.append(f"::{level} {text}::{_escape_data(f.message)}")
    return "\n".join(lines)


def _cell(value: str) -> str:
    return redact_text(value).replace("|", "\\|").replace("\n", " ")


def render_markdown(run: HealthRun, only_new: bool = False) -> str:
    """A compact report that is easy to paste into an issue or hand to an AI assistant."""
    lines = [f"# pyrepnix check: {run.status}", ""]
    if evidence := run.test_summary():
        lines.extend([evidence, ""])
    scoped = any(r.scope for r in run.results)
    if scoped:
        lines += ["| Category | Provider | Scope | Status | Findings |", "| --- | --- | --- | --- | --- |"]
    else:
        lines += ["| Category | Provider | Status | Findings |", "| --- | --- | --- | --- |"]
    for r in run.results:
        scope_cell = f" {_cell(r.scope or '')} |" if scoped else ""
        count = len(r.visible_findings(only_new))
        lines.append(f"| {category_label(r.category)} | {_cell(r.name)} |{scope_cell} {r.status} | {count} |")
    for message in _missing_messages(run):
        lines.append(f"\n**Missing required check** — {_cell(message)}")
    for r in run.results:
        findings = r.visible_findings(only_new)
        if not findings and not r.message and not r.test_counts and r.status != "error":
            continue
        lines += ["", f"## {r.name} ({category_label(r.category)})", ""]
        if r.test_counts:
            lines.append(r.test_counts.summary())
        if r.message:
            lines.append(("Check error: " if r.status == "error" else "") + _cell(r.message))
        for f in findings[:200]:
            loc = _location(f)
            tag = f" ({f.scope})" if f.scope else ""
            location = f" `{loc}`" if loc else ""
            lines.append(f"- **{f.severity}**{location}{tag} {_cell(f.message)}")
    return redact_text("\n".join(lines)) + "\n"
