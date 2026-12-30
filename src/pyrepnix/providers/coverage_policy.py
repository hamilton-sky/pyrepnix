"""Evaluate branch and diff line budgets from coverage.py JSON evidence."""

from __future__ import annotations

import json
import re
from typing import Any

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, RunInput
from pyrepnix.repository.changes import ChangedFilesError, changed_files
from pyrepnix.runners.command import MAX_OUTPUT, CommandResult, run_command


def _git(inp: RunInput, *args: str) -> str:
    result = run_command(["git", *args], inp.ctx.root, inp.timeout)
    if result.exit_code != 0 or len(result.stdout) >= MAX_OUTPUT:
        raise ValueError(f"git {args[0]} did not return a complete diff")
    return result.stdout


def _changed_counts(inp: RunInput, files: dict[str, Any]) -> tuple[int, int]:
    root, base = inp.ctx.root, inp.config.coverage_base
    changes = changed_files(root, base, inp.timeout)
    revision = _git(inp, "merge-base", base, "HEAD").strip() if base else "HEAD"
    untracked = set(_git(inp, "ls-files", "--others", "--exclude-standard", "-z").split("\0"))
    evidence = {(root / file).resolve(): record for file, record in files.items()}
    covered = total = 0
    for path in sorted(set(changes).intersection(inp.ctx.source_files)):
        if not path.endswith(".py"):
            continue
        source = root / path
        if path in untracked:
            added = set(range(1, len(source.read_bytes().splitlines()) + 1))
        else:
            patch = _git(
                inp, "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv", "-U0", revision, "--", path
            )
            added = set()
            for line in patch.splitlines():
                if hunk := re.match(r"^@@ -[0-9,]+ \+(\d+)(?:,(\d+))? @@", line):
                    start = int(hunk[1])
                    added.update(range(start, start + int(hunk[2] or "1")))
        if not added:
            continue
        record = evidence.get(source.resolve())
        if record is None:
            raise ValueError(f"No coverage evidence for changed source {path}")
        executed = set(record["executed_lines"])
        covered += len(added & executed)
        total += len(added & (executed | set(record["missing_lines"])))
    return covered, total


def _budget(label: str, covered: int, total: int, minimum: float, findings: list[Finding]) -> str:
    if type(covered) is not int or type(total) is not int or not 0 <= covered <= total:
        raise ValueError(f"Invalid {label} coverage totals")
    if not total:
        return f"No applicable {label}."
    actual = 100 * covered / total
    message = f"{label.capitalize()} covered {covered}/{total} ({actual:.2f}%, minimum {minimum:g}%)."
    if actual < minimum:
        findings.append(
            Finding(
                "coverage",
                "coverage",
                f"{label}-below-threshold",
                "error",
                message,
                rule_id=f"coverage/{label}",
                remediation=f"Add tests for uncovered {label}.",
            )
        )
    return message


def detailed_report(inp: RunInput, run: CommandResult, env: dict[str, str]) -> Outcome:
    report = inp.tmp / "coverage.json"
    result = run_command([*inp.command, "json", "-o", str(report)], inp.ctx.root, inp.timeout, env)
    commands = [run, result]
    if result.exit_code not in (0, 2):
        return Outcome(error=f"coverage json failed. {result.output[-500:]}", commands=commands)
    cfg = inp.config
    findings: list[Finding] = []
    messages = []
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
        totals = data["totals"]
        if cfg.coverage_min is not None:
            messages.append(
                _budget("lines", totals["covered_lines"], totals["num_statements"], cfg.coverage_min, findings)
            )
        elif result.exit_code == 2:
            findings.append(
                Finding(
                    "coverage",
                    "coverage",
                    "coverage-below-threshold",
                    "error",
                    "Coverage is below the configured coverage.py threshold.",
                    rule_id="coverage/threshold",
                )
            )
        if cfg.coverage_branches is not None:
            if not data["meta"]["branch_coverage"]:
                raise ValueError("Branch measurements unavailable")
            messages.append(
                _budget("branches", totals["covered_branches"], totals["num_branches"], cfg.coverage_branches, findings)
            )
        if cfg.coverage_changed_lines is not None:
            counts = _changed_counts(inp, data["files"])
            messages.append(_budget("changed-lines", *counts, cfg.coverage_changed_lines, findings))
    except (ChangedFilesError, KeyError, TypeError, ValueError, OSError) as error:
        return Outcome(error=f"Incomplete coverage evidence. {error}", commands=commands)
    return Outcome(findings=findings, commands=commands, message=" ".join(messages))
