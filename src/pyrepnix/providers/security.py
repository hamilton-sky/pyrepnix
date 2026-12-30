"""Dependency security, code security, secrets and license providers."""

from __future__ import annotations

import json
import re

from pyrepnix.core.models import Finding
from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.execution import _exec, _failed_to_run, _with_report_file, simple
from pyrepnix.providers.targets import source_targets
from pyrepnix.repository.detect import RepositoryContext


def _pip_licenses(inp: RunInput) -> Outcome:
    result = _exec(inp, ["--format=json", "--with-urls"])
    error = _failed_to_run(result, "pip-licenses")
    if error or result.exit_code != 0:
        return Outcome(error=error or f"pip-licenses failed.\n{result.output[-2000:]}", commands=[result])
    allow = {a.lower() for a in inp.config.license_allow}
    deny = {d.lower() for d in inp.config.license_deny}
    findings = []
    for pkg in json.loads(result.stdout or "[]"):
        name, license_text = pkg.get("Name", "?"), str(pkg.get("License", "UNKNOWN"))
        parts = {p.strip().lower() for p in re.split(r";|\bOR\b|\bAND\b", license_text) if p.strip()}
        denied = parts & deny
        not_allowed = allow and not (parts & allow)
        if denied or not_allowed:
            findings.append(
                Finding(
                    provider="pip-licenses",
                    category="licenses",
                    type="license-policy",
                    severity="error",
                    message=f"{name} {pkg.get('Version', '')} uses {license_text}, "
                    + ("which the policy denies." if denied else "which is not in the allowed list."),
                    rule_id="pip-licenses/policy",
                    metadata={"fingerprint": f"{name}:{license_text}"},
                )
            )
    return Outcome(findings=findings, commands=[result])


def _bandit_args(ctx: RepositoryContext) -> list[str]:
    args = ["-r", *source_targets(ctx), "-f", "json", "-q"]
    if "bandit" in ctx.tool:
        args[:0] = ["-c", "pyproject.toml"]
    return args


def _bandit_changed_args(ctx: RepositoryContext, paths: list[str]) -> list[str]:
    args = ["-f", "json", "-q", *paths]
    if "bandit" in ctx.tool:
        args[:0] = ["-c", "pyproject.toml"]
    return args


def _pip_audit_args(ctx: RepositoryContext) -> list[str]:
    args = ["-f", "json", "--progress-spinner", "off"]
    if ctx.has_file("requirements.txt") and ctx.venv_bin is None:
        args += ["-r", "requirements.txt"]
    return args


SECURITY_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="pip-audit",
        name="pip-audit",
        category="security",
        packages=("pip-audit",),
        binary="pip-audit",
        description="Checks installed or required packages against known vulnerabilities (queries PyPI/OSV online).",
        docs="https://github.com/pypa/pip-audit",
        run=simple("pip-audit", _pip_audit_args, n.pip_audit),
        usage=r"pip-audit",
        zero_config=True,
        priority="baseline",
    ),
    Provider(
        id="osv-scanner",
        name="OSV-Scanner",
        category="security",
        packages=(),
        binary="osv-scanner",
        description="Scans lock files against an offline OSV vulnerability database.",
        docs="https://google.github.io/osv-scanner/",
        run=simple(
            "OSV-Scanner",
            lambda ctx: ["scan", "source", "--offline-vulnerabilities", "--format=json", "--recursive", "."],
            n.osv_scanner,
        ),
        config_files=("osv-scanner.toml",),
        usage=r"osv-scanner",
        zero_config=True,
        binary_only=True,
    ),
)


CODE_SECURITY_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="bandit",
        name="Bandit",
        category="code-security",
        packages=("bandit",),
        binary="bandit",
        description="Finds common security issues in Python source code.",
        docs="https://bandit.readthedocs.io/",
        run=simple("Bandit", _bandit_args, n.bandit, changed_args=_bandit_changed_args),
        file_types=(".py",),
        tool_sections=("bandit",),
        config_files=(".bandit",),
        usage=r"(^|[\s/'\"])bandit([\s'\"]|$)",
        zero_config=True,
    ),
    Provider(
        id="semgrep",
        name="Semgrep",
        category="code-security",
        packages=("semgrep",),
        binary="semgrep",
        description="Runs your repository's own Semgrep rules.",
        docs="https://semgrep.dev/docs/",
        run=simple(
            "Semgrep",
            lambda ctx: ["scan", "--json", "--metrics", "off", "--config", ".semgrep.yml", "--error"],
            n.semgrep,
        ),
        config_files=(".semgrep.yml",),
        priority="advanced",
    ),
)


SECRETS_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="gitleaks",
        name="Gitleaks",
        category="secrets",
        packages=(),
        binary="gitleaks",
        description="Finds committed credentials and other secrets.",
        docs="https://github.com/gitleaks/gitleaks",
        run=_with_report_file(
            "Gitleaks",
            lambda inp, report: [
                "detect",
                "--source",
                ".",
                "--no-banner",
                "--redact",
                "--report-format",
                "json",
                "--report-path",
                str(report),
                "--exit-code",
                "1",
            ],
            n.gitleaks,
        ),
        config_files=(".gitleaks.toml",),
        usage=r"gitleaks",
        zero_config=True,
        binary_only=True,
    ),
)


LICENSE_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="pip-licenses",
        name="pip-licenses",
        category="licenses",
        packages=("pip-licenses",),
        binary="pip-licenses",
        description="Checks installed dependency licenses against your allow/deny policy.",
        docs="https://github.com/raimon49/pip-licenses",
        run=_pip_licenses,
        configured_check=lambda ctx, cfg: bool(cfg.license_allow or cfg.license_deny),
        priority="advanced",
    ),
)
