from __future__ import annotations

import sys
from threading import Event

from pyrepnix.check import run_check
from pyrepnix.config.settings import Config, CustomCheck
from pyrepnix.core.models import HealthResult
from pyrepnix.planning import Task, plan_tasks
from pyrepnix.preview import preview
from pyrepnix.repository.detect import detect_repository
from pyrepnix.scheduler import dependency_plan, schedule


def task(name: str, *required: str) -> Task:
    custom = CustomCheck(name, name, "lint", [sys.executable, "-c", "pass"], depends_on=required)
    return Task(name, name, ("lint",), custom=custom, command=custom.command)


def test_newly_ready_dependency_executes_while_independent_work_is_running():
    dependency_started = Event()
    dependent_finished = Event()
    tasks = [task("long"), task("prepare"), task("dependent", "prepare")]

    def execute(check):
        if check.id == "long":
            assert dependency_started.wait(5)
            assert dependent_finished.wait(5)
        elif check.id == "prepare":
            dependency_started.set()
        else:
            assert dependency_started.is_set()
            dependent_finished.set()
        return [HealthResult(check.id, check.name, check.category, "pass")]

    assert [result.provider for result in schedule(tasks, 2, execute)] == ["long", "prepare", "dependent"]


def test_failed_dependency_blocks_transitively_but_independent_checks_execute():
    tasks = [task("leaf", "child"), task("child", "failed"), task("failed"), task("healthy")]
    ran = []

    def execute(check):
        ran.append(check.id)
        return [HealthResult(check.id, check.name, check.category, "fail" if check.id == "failed" else "pass")]

    results = schedule(tasks, 2, execute)
    assert set(ran) == {"failed", "healthy"}
    assert [result.status for result in results] == ["error", "error", "fail", "pass"]
    assert results[0].blocked_by == ("child",)
    assert results[1].blocked_by == ("failed",)
    assert all(result.incomplete and not result.executed for result in results[:2])


def test_cycles_missing_and_unavailable_dependencies_are_explained_without_execution():
    tasks = [
        task("a", "b"),
        task("b", "a"),
        task("downstream", "a"),
        task("missing", "absent"),
        task("child", "unavailable"),
        task("unavailable"),
        task("ok"),
    ]
    tasks[5].unavailable = "tool missing"
    plan = dependency_plan(tasks)
    assert set(plan.blocked) == {0, 1, 2, 3, 4}
    assert "cycle" in plan.blocked[0].reason
    assert plan.blocked[3].by == ("absent",)
    assert plan.blocked[4].by == ("unavailable",)
    rows = {row["provider"]: row for row in preview(tasks, [], None, None)["tasks"]}
    assert rows["a"]["dependencyTasks"] == ["b"]
    assert "cycle" in rows["a"]["blockedReason"]
    assert rows["missing"]["dependsOn"] == ["absent"]


def test_dependency_failure_in_normal_check_keeps_child_from_running(repo):
    child_marker = repo.root / "child-ran"
    config = Config(
        custom_checks=[
            CustomCheck(
                "child",
                "Child",
                "lint",
                [sys.executable, "-c", f"open({str(child_marker)!r}, 'w').close()"],
                depends_on=("parent",),
            ),
            CustomCheck("parent", "Parent", "lint", [sys.executable, "-c", "raise SystemExit(1)"]),
        ]
    )
    report = run_check(detect_repository(repo.root), config, "lint", provenance=False)
    results = {result.provider: result for result in report.results}
    assert report.exit_code == 2
    assert results["child"].status == "error" and not results["child"].executed
    assert results["child"].to_dict()["blockedBy"] == ["parent"]
    assert not child_marker.exists()


def test_category_filter_does_not_silently_discard_prerequisite(repo):
    config = Config(
        custom_checks=[
            CustomCheck("lint", "Lint", "lint", [sys.executable, "-c", "pass"], depends_on=("prepare",)),
            CustomCheck("prepare", "Prepare", "format", [sys.executable, "-c", "pass"]),
        ]
    )
    tasks, missing = plan_tasks(detect_repository(repo.root), config, "lint")
    rows = {row["provider"]: row for row in preview(tasks, missing, None, None)["tasks"]}
    assert rows["lint"]["dependsOn"] == ["prepare"]
    assert "unselected" in rows["lint"]["blockedReason"]


def test_dependency_on_shared_pytest_result_does_not_require_coverage_success():
    from pyrepnix.providers.catalog import PROVIDERS_BY_ID

    pytest_task = Task("pytest", "pytest", ("tests",), provider=PROVIDERS_BY_ID["pytest"])
    coverage = Task("coverage", "coverage", ("coverage",), provider=PROVIDERS_BY_ID["coverage"], tests=pytest_task)
    tasks = [task("after-pytest", "pytest"), task("after-coverage", "coverage"), coverage]

    def execute(check):
        if check is coverage:
            return [
                HealthResult("pytest", "pytest", "tests", "pass"),
                HealthResult("coverage", "coverage", "coverage", "fail"),
            ]
        return [HealthResult(check.id, check.name, check.category, "pass")]

    results = schedule(tasks, 2, execute)
    assert [result.status for result in results] == ["pass", "error", "pass", "fail"]


def test_explicit_regression_category_without_configuration_is_incomplete(repo):
    ctx = detect_repository(repo.root)
    for category in ("api-compatibility", "performance"):
        tasks, missing = plan_tasks(ctx, Config(), category)
        assert not tasks and missing == [category]
        run = run_check(ctx, Config(), category, provenance=False)
        assert run.exit_code == 2 and run.missing_required == [category]
