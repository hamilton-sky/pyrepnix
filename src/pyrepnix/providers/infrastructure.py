"""Explicitly selected, local infrastructure configuration scanners."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pyrepnix.core.models import Finding, Severity
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.execution import Parser, _failed_to_run
from pyrepnix.runners.command import run_command

CHECKOV_FRAMEWORKS = ("terraform", "terraform_plan", "cloudformation", "dockerfile", "kubernetes", "arm")
# Trivy's Terraform scanner can download remote modules even with offline-scan enabled.
TRIVY_SCANNERS = "azure-arm,cloudformation,dockerfile,kubernetes"
SEVERITIES: dict[str, Severity] = {"CRITICAL": "error", "HIGH": "error", "MEDIUM": "warning", "LOW": "info"}


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("expected a report object")
    return value


def _records(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("expected a report list")
    return [_object(item) for item in value]


def _required_text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("required report text is missing")
    return value


def _optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _line(value: Any) -> int | None:
    return value if type(value) is int and value > 0 else None


def _severity(value: Any) -> Severity:
    return SEVERITIES.get(str(value).upper(), "warning")


def _local_path(value: str, root: str) -> str | None:
    base = Path(root).resolve()
    candidate = (base / value.replace("\\", "/")).resolve()
    if candidate.is_relative_to(base):
        return candidate.relative_to(base).as_posix()
    return None


def _checkov_path(value: str, root: str) -> str | None:
    # Checkov's file_path begins with a slash even when relative to the scan root.
    base = Path(root).resolve()
    reported = Path(value.replace("\\", "/"))
    if not reported.is_absolute() or reported.resolve().is_relative_to(base):
        return _local_path(value, root)
    candidate = base / value.lstrip("/")
    if not reported.exists() and candidate.is_file():
        return _local_path(str(candidate), root)
    return None


def checkov(output: str, root: str) -> list[Finding]:
    data = json.loads(output)
    reports = _records(data if isinstance(data, list) else [data])
    if not reports:
        raise ValueError("empty Checkov report")
    findings: list[Finding] = []
    for report in reports:
        if report.get("check_type") not in CHECKOV_FRAMEWORKS:
            raise ValueError("unsupported Checkov framework")
        results = _object(report["results"])
        failed = _records(results["failed_checks"])
        summary = _object(report["summary"])
        if type(summary.get("failed")) is not int or summary["failed"] != len(failed):
            raise ValueError("Checkov failure count does not match diagnostics")
        if summary.get("parsing_errors", 0) or results.get("parsing_errors"):
            raise ValueError("Checkov reported configuration parsing errors")
        for item in failed:
            rule = _required_text(item["check_id"])
            path = _checkov_path(_required_text(item["file_path"]), root)
            lines = item.get("file_line_range")
            start = _line(lines[0]) if isinstance(lines, list) and lines else None
            resource = _optional_text(item.get("resource"))
            findings.append(
                Finding(
                    provider="checkov",
                    category="code-security",
                    type="infrastructure-misconfiguration",
                    severity=_severity(item.get("severity")),
                    message=_required_text(item["check_name"]),
                    rule_id=f"checkov/{rule}",
                    file=path,
                    line=start,
                    documentation_url=_optional_text(item.get("guideline")),
                    metadata={"fingerprint": resource} if resource else {},
                )
            )
    return findings


def trivy(output: str, root: str) -> list[Finding]:
    report = _object(json.loads(output))
    if report.get("SchemaVersion") != 2 or report.get("ArtifactType") != "filesystem":
        raise ValueError("unsupported Trivy filesystem report")
    _required_text(report["ArtifactName"])
    findings = []
    # Trivy omits the Results field when it discovers no targets.
    for result in _records(report.get("Results", [])):
        target = _required_text(result["Target"])
        if any(result.get(key) for key in ("Vulnerabilities", "Secrets", "Licenses")):
            raise ValueError("unexpected non-configuration scanner results")
        misconfigurations = _records(result.get("Misconfigurations", []))
        if "MisconfSummary" in result:
            summary = _object(result["MisconfSummary"])
            if type(summary.get("Failures")) is not int or summary["Failures"] != len(misconfigurations):
                raise ValueError("Trivy failure count does not match diagnostics")
        for item in misconfigurations:
            rule = _required_text(item["ID"])
            if item.get("Status", "FAIL") != "FAIL":
                raise ValueError("unsupported Trivy misconfiguration status")
            cause = _object(item.get("CauseMetadata") or {})
            resource = _optional_text(cause.get("Resource"))
            findings.append(
                Finding(
                    provider="trivy",
                    category="code-security",
                    type="infrastructure-misconfiguration",
                    severity=_severity(item.get("Severity")),
                    message=_required_text(item["Message"]),
                    rule_id=f"trivy/{rule}",
                    file=_local_path(target, root),
                    line=_line(cause.get("StartLine")),
                    title=_optional_text(item.get("Title")),
                    remediation=_optional_text(item.get("Resolution")),
                    documentation_url=_optional_text(item.get("PrimaryURL")),
                    metadata={"fingerprint": resource} if resource else {},
                )
            )
    return findings


def _scan(inp: RunInput, name: str, args: list[str], parse: Parser, config_flag: str) -> Outcome:
    if not inp.command:
        return Outcome(error=f"{name} executable is unavailable.")
    # A repository's scanner-specific configuration can load custom executable checks or remote policies.
    config = inp.tmp / f"{name.lower()}-config.yaml"
    config.write_text("{}\n", encoding="utf-8")
    result = run_command(
        [*inp.command, config_flag, str(config), *args],
        inp.cwd,
        inp.timeout,
        unset_env_prefixes=(
            "TRIVY_",
            "CKV_",
            "BC_",
            "PRISMA_",
            "CHECKOV_",
            "DOWNLOAD_EXTERNAL_MODULES",
            "EXTERNAL_CHECKS_",
            "EXTERNAL_MODULES_",
        ),
    )
    error = _failed_to_run(result, name)
    if error:
        return Outcome(error=error, commands=[result])
    if result.truncated or result.exit_code not in (0, 1):
        return Outcome(
            error=f"{name} returned an incomplete report or exited with code {result.exit_code}.", commands=[result]
        )
    try:
        findings = parse(result.stdout, str(inp.ctx.root))
    except (ValueError, KeyError, TypeError, AttributeError):
        return Outcome(error=f"{name} returned a malformed or unsupported report.", commands=[result])
    if result.exit_code == 1 and not findings:
        return Outcome(error=f"{name} exited with code 1 without usable findings.", commands=[result])
    return Outcome(findings=findings, commands=[result])


def _checkov(inp: RunInput) -> Outcome:
    return _scan(
        inp,
        "Checkov",
        [
            "--directory",
            ".",
            "--framework",
            *CHECKOV_FRAMEWORKS,
            "--quiet",
            "--output",
            "json",
            "--skip-download",
            "--skip-results-upload",
            "--download-external-modules",
            "false",
        ],
        checkov,
        "--config-file",
    )


def _trivy(inp: RunInput) -> Outcome:
    # Local cache and module directory also avoid loading user's installed custom Trivy modules.
    return _scan(
        inp,
        "Trivy",
        [
            "fs",
            "--scanners",
            "misconfig",
            "--misconfig-scanners",
            TRIVY_SCANNERS,
            "--offline-scan",
            "--skip-check-update",
            "--skip-db-update",
            "--skip-java-db-update",
            "--skip-version-check",
            "--disable-telemetry",
            "--cache-dir",
            str(inp.tmp / "trivy-cache"),
            "--module-dir",
            str(inp.tmp / "trivy-modules"),
            "--format",
            "json",
            "--exit-code",
            "1",
            ".",
        ],
        trivy,
        "--config",
    )


INFRA_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="checkov",
        name="Checkov",
        category="code-security",
        packages=(),
        binary="checkov",
        description="Checks existing local infrastructure files for security misconfigurations.",
        docs="https://www.checkov.io/",
        run=_checkov,
        binary_only=True,
        applies=lambda ctx: False,
        applies_by_config=lambda cfg: "checkov" in cfg.infrastructure_tools,
        configured_check=lambda ctx, cfg: "checkov" in cfg.infrastructure_tools,
        priority="advanced",
    ),
    Provider(
        id="trivy",
        name="Trivy",
        category="code-security",
        packages=(),
        binary="trivy",
        description="Scans local container and infrastructure configuration files for misconfigurations.",
        docs="https://trivy.dev/",
        run=_trivy,
        binary_only=True,
        applies=lambda ctx: False,
        applies_by_config=lambda cfg: "trivy" in cfg.infrastructure_tools,
        configured_check=lambda ctx, cfg: "trivy" in cfg.infrastructure_tools,
        priority="advanced",
    ),
)
