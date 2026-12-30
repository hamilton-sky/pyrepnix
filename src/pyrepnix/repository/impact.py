"""Select workspace tests by following reverse local distribution dependencies."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Collection

from pyrepnix.repository.detect import RepositoryContext, collect_dependencies, normalize_name
from pyrepnix.repository.scopes import scope_of
from pyrepnix.repository.toml import TOMLDecodeError, load_toml


def scope_impact(ctx: RepositoryContext, changed: Collection[str]) -> dict[str, str]:
    """Explain one shortest path from each selected member back to a change."""
    direct = {scope_of(path, ctx.scopes) for path in changed}
    reasons = {s.path: "root or affected scope" for s in ctx.scopes if s.path in direct}
    if len(ctx.scopes) < 2 or not changed:
        return {**reasons, ".": "root or affected scope"}

    names = {s.path: normalize_name(s.name) for s in ctx.scopes}
    consumers: dict[str, list[str]] = defaultdict(list)
    requirements: dict[str, list[str]] = defaultdict(list)
    for file in ctx.files:
        if "requirements" not in file:
            continue
        owner = scope_of(file, ctx.scopes)
        if owner and owner != ".":
            requirements[owner].append(file.removeprefix(owner + "/"))
    for member in ctx.scopes:
        folder = ctx.root / member.path
        try:
            if member.path == ".":
                data, deps = ctx.pyproject, ctx.dependencies
            else:
                data = load_toml(folder / "pyproject.toml")
                deps = collect_dependencies(folder, data, requirements[member.path])
            dynamic = data.get("project", {}).get("dynamic", [])
            if "dependencies" in dynamic or "optional-dependencies" in dynamic:
                return dict.fromkeys(names, f"dynamic dependencies in {member.path}")
        except (TOMLDecodeError, UnicodeDecodeError, OSError, AttributeError, TypeError):
            return dict.fromkeys(names, f"unknown dependencies in {member.path}")
        for dependency in deps:
            consumers[dependency].append(member.path)

    # Root tests always run. Only trace consumers of the root package if it is itself affected.
    queue = deque(reasons)
    while queue:
        path = queue.popleft()
        for consumer in consumers[names[path]]:
            if consumer not in reasons:
                reasons[consumer] = f"depends on {path}" if path in direct else f"depends on {path} ({reasons[path]})"
                queue.append(consumer)
    reasons.setdefault(".", "root or affected scope")
    return reasons
