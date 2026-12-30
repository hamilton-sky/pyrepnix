"""Resolve task dependencies and run only work with satisfied prerequisites."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import suppress
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from pyrepnix.core.models import HealthResult
from pyrepnix.planning import Task


@dataclass(frozen=True)
class Block:
    reason: str
    by: tuple[str, ...]


@dataclass
class Schedule:
    dependencies: dict[int, set[int]]
    blocked: dict[int, Block]
    requirements: dict[int, dict[int, set[str]]]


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
            blocked[index] = Block("Missing or unselected prerequisites: " + ", ".join(missing), missing)

    sorter = TopologicalSorter(dependencies)
    # Independent acyclic work is still safe to execute after a cycle is detected.
    with suppress(CycleError):
        sorter.prepare()
    ordered: set[int] = set()
    while sorter.is_active():
        ready = sorter.get_ready()
        for index in ready:
            bad = tuple(
                sorted(
                    {
                        tasks[parent].id
                        for parent in dependencies[index]
                        if parent in blocked or tasks[parent].unavailable or tasks[parent].skip
                    }
                )
            )
            if bad and index not in blocked:
                blocked[index] = Block("Unavailable prerequisites: " + ", ".join(bad), bad)
        ordered.update(ready)
        sorter.done(*ready)

    for index in dependencies.keys() - ordered:
        bad = tuple(sorted({tasks[parent].id for parent in dependencies[index] if parent not in ordered}))
        blocked.setdefault(index, Block("Dependency cycle or cyclic prerequisites: " + ", ".join(bad), bad))
    return Schedule(dependencies, blocked, requirements)


def blocked_results(task: Task, block: Block) -> list[HealthResult]:
    return [
        HealthResult(
            part.provider.id if part.provider else part.id,
            part.name,
            part.category,
            "error",
            message=block.reason,
            scope=part.scope,
            configured=part.configured,
            available=not part.unavailable,
            reason="blocked by prerequisites",
            paths=part.paths,
            diagnostic=part.diagnostic,
            depends_on=part.depends_on,
            blocked_by=block.by,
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
                if not plan.dependencies[index] <= finished.keys():
                    continue
                if bad := tuple(
                    sorted(
                        {
                            result.provider + (f"@{result.scope}" if result.scope else "")
                            for parent in plan.dependencies[index]
                            for result in finished[parent]
                            if result.provider in plan.requirements[index][parent]
                            and (result.incomplete or result.status in ("fail", "error", "skipped"))
                        }
                    )
                ):
                    finished[index] = blocked_results(
                        tasks[index], Block("Failed prerequisites: " + ", ".join(bad), bad)
                    )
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
