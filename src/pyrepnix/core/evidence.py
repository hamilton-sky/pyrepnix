"""Execution evidence for a provider in an individual repository scope."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CoverageEvidence:
    provider: str
    category: str
    scope: str | None
    executed: bool
    verified: bool
    files_checked: tuple[str, ...] | None = None
    """None means the exact checked files are unknown; an empty tuple means no files were checked."""
    files_excluded: tuple[str, ...] = ()
    reason: str = ""

    def __post_init__(self) -> None:
        if self.verified and not self.executed:
            raise ValueError("verified coverage requires execution")

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "category": self.category,
            "scope": self.scope,
            "executed": self.executed,
            "verified": self.verified,
            "filesChecked": list(self.files_checked) if self.files_checked is not None else None,
            "filesExcluded": list(self.files_excluded),
            "reason": self.reason,
        }
