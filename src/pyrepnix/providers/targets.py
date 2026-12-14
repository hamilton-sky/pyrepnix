"""Pick which paths to hand to tools that need explicit targets."""

from __future__ import annotations

from pyrepnix.repository.detect import RepositoryContext


def source_targets(ctx: RepositoryContext) -> list[str]:
    """Top-level directories and files holding production Python code (tests excluded)."""
    if any(f.startswith("src/") for f in ctx.source_files):
        return ["src"]
    tops: list[str] = []
    for rel in ctx.source_files:
        head = rel.split("/", 1)[0]
        if head in ("tests", "test", "docs", "examples", "scripts") or head.startswith("."):
            continue
        if head not in tops:
            tops.append(head)
    return tops or ["."]


def all_targets(ctx: RepositoryContext) -> list[str]:
    targets = source_targets(ctx)
    if targets == ["."]:
        return targets
    for name in ("tests", "test"):
        if any(f.startswith(f"{name}/") for f in ctx.test_files) and name not in targets:
            targets.append(name)
    return targets
