"""Member-scoped repository metadata and the local distribution dependency graph."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pyrepnix.repository.detect import RepositoryContext, _context, normalize_name
from pyrepnix.repository.scopes import scope_of

if TYPE_CHECKING:
    from pyrepnix.config.settings import Config
    from pyrepnix.providers.base import Provider


def members(ctx: RepositoryContext) -> dict[str, RepositoryContext]:
    """Build contexts from the original file inventory, assigning files to their closest owner."""
    return ctx.workspace_members


def member_contexts(ctx: RepositoryContext) -> dict[str, RepositoryContext]:
    files: dict[str, list[str]] = {scope.path: [] for scope in ctx.scopes}
    for rel in ctx.files:
        owner = scope_of(rel, ctx.scopes) or "."
        files[owner].append(rel if owner == "." else rel.removeprefix(owner + "/"))
    return {scope.path: _context(ctx.root / scope.path, files[scope.path], single_scope=True) for scope in ctx.scopes}


def applicability(provider: Provider, ctx: RepositoryContext, config: Config) -> dict[str, bool]:
    """Evaluate the provider's applicability contract independently for each workspace member."""
    from pyrepnix.providers.base import provider_applies

    return {path: provider_applies(provider, member, config) for path, member in members(ctx).items()}


def graph(ctx: RepositoryContext) -> dict[str, Any]:
    """Edges point from the consumer to its local dependency."""
    contexts = members(ctx)
    nodes = []
    names: dict[str, list[str]] = {}
    for scope in ctx.scopes:
        member = contexts[scope.path]
        nodes.append({"path": scope.path, "name": scope.name, "roles": member.roles, "hasTests": scope.has_tests})
        names.setdefault(normalize_name(scope.name), []).append(scope.path)
    edges = [
        {"source": path, "target": target, "dependency": dependency}
        for path, member in contexts.items()
        for dependency in sorted(member.dependencies)
        for target in names.get(dependency, [])
        if path != target
    ]
    return {"nodes": nodes, "edges": edges}


def render_graph(data: dict[str, Any]) -> str:
    lines = ["Workspace graph"]
    for node in data["nodes"]:
        lines.append(f"  {node['path']} ({node['name']}) [{', '.join(node['roles'])}]")
    for edge in data["edges"]:
        lines.append(f"  {edge['source']} -> {edge['target']} ({edge['dependency']})")
    return "\n".join(lines)
