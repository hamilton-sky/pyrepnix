from __future__ import annotations

import sys
import time
from threading import Lock

from pyrepnix.config.settings import CustomCheck
from pyrepnix.core.models import HealthResult
from pyrepnix.planning import Task
from pyrepnix.preview import preview, render_preview
from pyrepnix.providers.catalog import PROVIDERS_BY_ID
from pyrepnix.scheduler import dependency_plan, schedule


def task(name: str, *required: str) -> Task:
    custom = CustomCheck(name, name, "lint", [sys.executable, "-c", "pass"], depends_on=required)
    return Task(name, name, ("lint",), custom=custom, command=custom.command)


def test_cycle_members_and_downstream_checks_are_distinct():
    tasks = [
        task("outer", "inner"),
        task("inner", "a"),
        task("a", "b"),
        task("b", "a"),
        task("self", "self"),
        task("independent"),
    ]
    schedule_plan = dependency_plan(tasks)
    assert schedule_plan.cycles == {2: {2, 3}, 3: {2, 3}, 4: {4}}
    assert schedule_plan.transitive[0] == {1, 2, 3}
    assert schedule_plan.transitive[2] == {3}
    assert schedule_plan.transitive[4] == set()
    plan = preview(tasks, [], None, None)
    rows = {row["provider"]: row for row in plan["tasks"]}
    assert rows["outer"]["blockedKind"] == "prerequisite"
    assert rows["outer"]["dependencyCycle"] == []
    assert rows["outer"]["transitiveDependencyTasks"] == ["a", "b", "inner"]
    assert ["outer", "inner", "a", "b", "a"] in rows["outer"]["dependencyChains"]
    assert rows["a"]["dependencyCycle"] == ["a", "b"]
    assert rows["a"]["blockedKind"] == "cycle"
    assert rows["self"]["dependencyChains"] == [["self", "self"]]
    assert rows["independent"]["blockedKind"] is None
    assert "Blocked chain outer -> inner -> a -> b -> a" in render_preview(plan)


def test_missing_and_unavailable_roots_are_identified_in_chains():
    tasks = [task("leaf", "child"), task("child", "missing", "tool"), task("missing", "absent"), task("tool")]
    tasks[-1].unavailable = "not installed"
    plan = dependency_plan(tasks)
    assert plan.blocked[0].by == ("child",)
    assert set(plan.blocked[0].chains) == {("leaf", "child", "missing", "absent"), ("leaf", "child", "tool")}
    assert plan.blocked[2].kind == "missing"
    assert 3 not in plan.blocked


def test_scoped_prerequisite_labels_are_unique():
    pytest = PROVIDERS_BY_ID["pytest"]
    tasks = [
        task("after", "pytest"),
        Task("pytest@a", "pytest a", ("tests",), provider=pytest, scope="a"),
        Task("pytest@b", "pytest b", ("tests",), provider=pytest, scope="b", unavailable="missing"),
    ]
    row = preview(tasks, [], None, None)["tasks"][0]
    assert row["dependencyTasks"] == ["pytest@a", "pytest@b"]
    assert row["transitiveDependencyTasks"] == ["pytest@a", "pytest@b"]
    assert row["dependencyChains"] == [["after", "pytest@b"]]


def test_runtime_failure_chains_reach_failed_prerequisite():
    tasks = [task("leaf", "child"), task("child", "root"), task("root")]

    def execute(check):
        assert check.id == "root"
        return [HealthResult(check.id, check.name, check.category, "fail")]

    results = schedule(tasks, 2, execute)
    assert results[0].to_dict()["dependencyChains"] == [["leaf", "child", "root"]]
    assert results[0].to_dict()["blockedKind"] == "failed"
    assert "leaf -> child -> root" in results[0].message


def test_exclusive_tasks_drain_workers_before_running():
    tasks = [task("first"), task("benchmark", "first"), task("last"), task("other")]
    tasks[1].exclusive = True
    active: set[str] = set()
    completed: set[str] = set()
    lock = Lock()

    def execute(check):
        with lock:
            if check.exclusive:
                assert active == set()
                assert "first" in completed
            else:
                assert "benchmark" not in active
            active.add(check.id)
        time.sleep(0.025)
        with lock:
            active.remove(check.id)
            completed.add(check.id)
        return [HealthResult(check.id, check.name, check.category, "pass")]

    results = schedule(tasks, 3, execute)
    assert {result.provider for result in results} == completed


def test_repeated_diamonds_bound_failure_paths():
    tasks = [task("root")]
    parents = ["root"]
    for layer in range(20):
        names = [f"{layer}-a", f"{layer}-b"]
        tasks.extend(task(name, *parents) for name in names)
        parents = names

    def execute(check):
        assert check.id == "root"
        return [HealthResult(check.id, check.name, check.category, "fail")]

    leaf = schedule(tasks, 2, execute)[-1]
    assert leaf.blocked_by == ("18-a", "18-b")
    assert len(leaf.dependency_chains) == 1
    assert leaf.dependency_chains[0][-1] == "root"
