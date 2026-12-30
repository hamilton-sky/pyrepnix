"""Resolve task dependencies and run only work with satisfied prerequisites."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass

from pyrepnix.core.models import HealthResult
from pyrepnix.planning import Task


@dataclass(frozen=True)
class Block:
    reason: str
    by: tuple[str, ...]
    kind: str
    chains: tuple[tuple[str, ...], ...]


@dataclass
class Schedule:
    dependencies: dict[int, set[int]]
    blocked: dict[int, Block]
    requirements: dict[int, dict[int, set[str]]]
    transitive: dict[int, set[int]]
    cycles: dict[int, set[int]]


def task_label(task: Task) -> str:
    suffix = f"@{task.scope}" if task.scope else ""
    return task.id if task.id.endswith(suffix) else task.id + suffix


def _predecessors(start: int, dependencies: dict[int, set[int]]) -> dict[int, int]:
    """Find shortest paths to prerequisites, including a return to start for cyclic work."""
    predecessors: dict[int, int] = {}
    pending = deque([start])
    while pending:
        node = pending.popleft()
        for parent in sorted(dependencies[node]):
            if parent in predecessors:
                continue
            predecessors[parent] = node
            if parent != start:
                pending.append(parent)
    return predecessors


def _path(start: int, target: int, predecessors: dict[int, int]) -> list[int]:
    nodes = [target]
    while True:
        target = predecessors[target]
        nodes.append(target)
        if target == start:
            return list(reversed(nodes))


def dependency_plan(tasks: list[Task]) -> Schedule:
    """Resolve provider/custom IDs to all selected work units, including shared test runs."""
    providers: dict[str, set[int]] = {}
    for index, task in enumerate(tasks):
        for part in task.parts:
            provider = part.provider.id if part.provider else part.id
            providers.setdefault(provider, set()).add(index)

    dependencies: dict[int, set[int]] = {}
    requirements: dict[int, dict[int, set[str]]] = {}
    blocked: dict[int, Block] = {}
    for index, task in enumerate(tasks):
        required = {dependency for part in task.parts for dependency in part.depends_on}
        requirements[index] = {}
        for dependency in required:
            for parent in providers.get(dependency, ()):
                requirements[index].setdefault(parent, set()).add(dependency)
        dependencies[index] = set(requirements[index])
        if missing := tuple(sorted(required - providers.keys())):
            blocked[index] = Block(
                "Missing or unselected prerequisites: " + ", ".join(missing),
                missing,
                "missing",
                tuple((task_label(task), parent) for parent in missing),
            )

    transitive = {index: set(_predecessors(index, dependencies)) for index in dependencies}
    cycles = {
        index: {parent for parent in reachable if index in transitive[parent]}
        for index, reachable in transitive.items()
        if index in reachable
    }
    labels = [task_label(task) for task in tasks]
    for index, members in cycles.items():
        cycle = tuple(labels[node] for node in _path(index, index, _predecessors(index, dependencies)))
        parents = tuple(sorted({labels[parent] for parent in dependencies[index] & members}))
        previous = blocked.get(index)
        blocked[index] = Block(
            "Dependency cycle: " + " -> ".join(cycle) + (f"; {previous.reason}" if previous else ""),
            tuple(sorted(set(parents) | set(previous.by if previous else ()))),
            "cycle",
            (cycle, *(previous.chains if previous else ())),
        )

    # Every remaining block has a path to a missing, cyclic, unavailable or skipped prerequisite.
    roots = dict(blocked)
    for index, task in enumerate(tasks):
        if index in roots:
            continue
        if task.unavailable or task.skip:
            roots[index] = Block(
                task.unavailable or task.skip or "", (labels[index],), "unavailable", ((labels[index],),)
            )

    for index in dependencies:
        if index in blocked:
            continue
        blocked_parents = {
            parent for parent in dependencies[index] if parent in roots or transitive[parent] & roots.keys()
        }
        if not blocked_parents:
            continue
        chains = set()
        predecessors = _predecessors(index, dependencies)
        for root in predecessors.keys() & roots.keys():
            path = _path(index, root, predecessors)
            for chain in roots[root].chains:
                chains.add((*[labels[node] for node in path[:-1]], *chain))
        ordered_chains = tuple(sorted(chains))
        by = tuple(sorted({labels[parent] for parent in blocked_parents}))
        blocked[index] = Block(
            "Blocked by prerequisites: " + ", ".join(by),
            by,
            "prerequisite",
            ordered_chains,
        )
    for index, reachable in transitive.items():
        reachable.discard(index)
    return Schedule(dependencies, blocked, requirements, transitive, cycles)


def blocked_results(task: Task, block: Block) -> list[HealthResult]:
    return [
        HealthResult(
            part.provider.id if part.provider else part.id,
            part.name,
            part.category,
            "error",
            message="\n".join((block.reason, *("Blocked chain " + " -> ".join(chain) for chain in block.chains))),
            scope=part.scope,
            configured=part.configured,
            available=not part.unavailable,
            reason="blocked by prerequisites",
            paths=part.paths,
            diagnostic=part.diagnostic,
            depends_on=part.depends_on,
            blocked_by=block.by,
            blocked_kind=block.kind,
            dependency_chains=block.chains,
        )
        for part in task.parts
    ]


def schedule(tasks: list[Task], workers: int, execute: Callable[[Task], list[HealthResult]]) -> list[HealthResult]:
    """Keep worker slots busy as dependencies finish while preserving plan order in the output."""
    plan = dependency_plan(tasks)
    finished = {index: blocked_results(tasks[index], block) for index, block in plan.blocked.items()}
    pending = set(range(len(tasks))) - finished.keys()
    active: dict[Future[list[HealthResult]], int] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while pending or active:
            for index in sorted(pending):
                if any(tasks[running].exclusive for running in active.values()):
                    break
                if not plan.dependencies[index] <= finished.keys():
                    continue
                failed = [
                    result
                    for parent in plan.dependencies[index]
                    for result in finished[parent]
                    if result.provider in plan.requirements[index][parent]
                    and (result.incomplete or result.status in ("fail", "error", "skipped"))
                ]
                if failed:
                    by = set()
                    # A diamond graph can have exponentially many paths to one failure.
                    shortest: dict[str, tuple[str, ...]] = {}
                    for result in failed:
                        label = result.provider + (f"@{result.scope}" if result.scope else "")
                        by.add(label)
                        for chain in result.dependency_chains or ((label,),):
                            candidate = (task_label(tasks[index]), label, *chain[1:])
                            previous = shortest.get(chain[-1])
                            if previous is None or (len(candidate), candidate) < (len(previous), previous):
                                shortest[chain[-1]] = candidate
                    bad = tuple(sorted(by))
                    finished[index] = blocked_results(
                        tasks[index],
                        Block(
                            "Failed prerequisites: " + ", ".join(bad), bad, "failed", tuple(sorted(shortest.values()))
                        ),
                    )
                elif tasks[index].exclusive and active:
                    break
                elif len(active) < workers:
                    active[pool.submit(execute, tasks[index])] = index
                else:
                    continue
                pending.remove(index)
            if active:
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in done:
                    finished[active.pop(future)] = future.result()
    return [result for index in range(len(tasks)) for result in finished[index]]
