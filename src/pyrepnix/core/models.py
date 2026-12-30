"""Plain data types shared across pyrepnix."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from pyrepnix.core.evidence import CoverageEvidence

Severity = Literal["info", "warning", "error"]
Status = Literal["pass", "warn", "fail", "error", "skipped"]
Priority = Literal["baseline", "optional", "advanced"]
Coverage = Literal["covered", "partial", "missing", "not-applicable", "off"]

TEST_CATEGORIES = frozenset({"tests", "property-testing", "interactions", "visual-regression", "runtime-accessibility"})

SEVERITY_ORDER: dict[str, int] = {"info": 0, "warning": 1, "error": 2}


def severity_at_least(severity: str, threshold: str) -> bool:
    return SEVERITY_ORDER[severity] >= SEVERITY_ORDER[threshold]


@dataclass
class Finding:
    provider: str
    category: str
    type: str
    severity: Severity
    message: str
    rule_id: str | None = None
    title: str | None = None
    file: str | None = None
    line: int | None = None
    column: int | None = None
    scope: str | None = None
    remediation: str | None = None
    documentation_url: str | None = None
    baseline_state: Literal["new", "existing"] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    fingerprint: str = ""
    id: str = ""

    def __post_init__(self) -> None:
        # Same scheme as RepNix: a stable fingerprint ignores the message text so a reworded
        # finding at the same place still matches its baseline entry.
        if not self.fingerprint:
            extra = self.metadata.get("fingerprint") or self.metadata.get("command") or ""
            parts = [
                self.provider,
                self.rule_id or self.type,
                self.scope or ".",
                self.file or "",
                "" if self.line is None else str(self.line),
                "" if self.column is None else str(self.column),
                self.type,
                str(extra),
            ]
            self.fingerprint = hashlib.sha256("\0".join(parts).encode()).hexdigest()[:24]
        if not self.id:
            self.id = hashlib.sha256(f"{self.fingerprint}\0{self.message}".encode()).hexdigest()[:16]

    def with_scope(self, scope: str | None) -> None:
        """Attribute the finding to a scope and recompute the ids that depend on it."""
        self.scope = scope
        self.fingerprint = self.id = ""
        self.__post_init__()

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, {}, "")}


@dataclass(frozen=True)
class TestCounts:
    collected: int
    passed: int
    failed: int
    errored: int
    skipped: int

    def __post_init__(self) -> None:
        if any(type(n) is not int or n < 0 for n in asdict(self).values()):
            raise ValueError("test counts must be non-negative integers")
        if self.collected != self.passed + self.failed + self.errored + self.skipped:
            raise ValueError("test counts do not add up to collected")

    @property
    def executed(self) -> int:
        return self.collected - self.skipped

    def to_dict(self) -> dict[str, int]:
        return {**asdict(self), "executed": self.executed}

    def summary(self) -> str:
        return (
            f"{self.executed} of {self.collected} executed, {self.passed} passed, "
            f"{self.failed} failed, {self.errored} errored, {self.skipped} skipped"
        )


@dataclass
class HealthResult:
    provider: str
    name: str
    category: str
    status: Status
    findings: list[Finding] = field(default_factory=list)
    duration_ms: int = 0
    message: str | None = None
    command: list[str] | None = None
    scope: str | None = None
    test_counts: TestCounts | None = None
    configured: bool = False
    available: bool = True
    executed: bool = False
    reason: str = ""
    paths: list[str] | None = None
    commands: list[list[str]] = field(default_factory=list)
    tool_version: str | None = None
    diagnostic: dict[str, Any] = field(default_factory=dict)
    depends_on: tuple[str, ...] = ()
    blocked_by: tuple[str, ...] = ()
    cache_hit: bool = False
    cached_duration_ms: int | None = None
    blocked_kind: str | None = None
    dependency_chains: tuple[tuple[str, ...], ...] = ()
    coverage_evidence: list[CoverageEvidence] = field(default_factory=list)

    @property
    def incomplete(self) -> bool:
        return self.status == "error" or (
            self.category in TEST_CATEGORIES
            and (
                (self.test_counts is not None and self.test_counts.executed == 0)
                or (self.provider in ("pytest", "unittest") and self.status == "warn" and not self.findings)
            )
        )

    @property
    def test_evidence(self) -> str:
        if self.incomplete or self.status == "skipped":
            return "incomplete"
        return "verified" if self.test_counts else "unknown"

    def import_failures(self, only_new: bool) -> list[dict[str, Any]]:
        groups: dict[tuple[str, str | None], dict[str, Any]] = {}
        for f in self.visible_findings(only_new):
            if f.type != "import-failed":
                continue
            kind, module = f.metadata["exception"], f.metadata["module"]
            group = groups.setdefault(
                (kind, module), {"exception": kind, "module": module, "files": [], "candidatePaths": []}
            )
            group["files"].append(f.file)
            group["candidatePaths"] = sorted(set(group["candidatePaths"]) | set(f.metadata["candidatePaths"]))
        return list(groups.values())

    def visible_findings(self, only_new: bool) -> list[Finding]:
        return [f for f in self.findings if f.baseline_state == "new"] if only_new else self.findings

    def to_dict(self, only_new: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "provider": self.provider,
            "name": self.name,
            "category": self.category,
            "status": self.status,
            "durationMs": self.duration_ms,
            "configured": self.configured,
            "available": self.available,
            "executed": self.executed,
            "incomplete": self.incomplete,
            "reason": self.reason,
            "paths": self.paths,
            "toolVersion": self.tool_version,
            "findings": [f.to_dict() for f in self.visible_findings(only_new)],
            "coverageEvidence": [evidence.to_dict() for evidence in self.coverage_evidence],
        }
        if self.category in TEST_CATEGORIES:
            counts = self.test_counts
            data["testCounts"] = counts.to_dict() if counts else None
            data["testEvidence"] = self.test_evidence
        data.update(self.diagnostic)
        if self.depends_on:
            data["dependsOn"] = list(self.depends_on)
        if self.blocked_by:
            data["blockedBy"] = list(self.blocked_by)
        if self.blocked_kind:
            data["blockedKind"] = self.blocked_kind
        if self.dependency_chains:
            data["dependencyChains"] = [list(chain) for chain in self.dependency_chains]
        if self.cache_hit:
            data["cacheHit"] = True
            data["cachedDurationMs"] = self.cached_duration_ms
        if self.provider == "isolated-imports":
            data["importFailures"] = self.import_failures(only_new)
        if self.commands and self.commands != [self.command]:
            data["commands"] = self.commands
        if self.message:
            data["message"] = self.message
        if self.command:
            data["command"] = self.command
        if self.scope:
            data["scope"] = self.scope
        return data


@dataclass
class Detection:
    """What pyrepnix knows about one provider in one repository."""

    installed: bool
    configured: bool
    active: bool
    evidence: list[str] = field(default_factory=list)
    config_files: list[str] = field(default_factory=list)


@dataclass
class Recommendation:
    provider: str
    category: str
    priority: Priority
    reason: str
    install: list[str] = field(default_factory=list)
