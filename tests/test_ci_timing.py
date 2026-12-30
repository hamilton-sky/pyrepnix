from __future__ import annotations

import json

import pytest

from pyrepnix import ci_timing
from pyrepnix.cli import main
from pyrepnix.runners.command import CommandResult


def stamp(seconds):
    return f"2026-12-16T15:20:{seconds:02}Z"


def job(name="linux", created=0, start=5, end=30, **kwargs):
    return dict(
        name=name,
        created_at=stamp(created),
        started_at=stamp(start),
        completed_at=stamp(end),
        workflow_name="CI",
        run_id=1,
        status="completed",
        **kwargs,
    )


def step(name, start):
    return {"name": name, "started_at": stamp(start)}


def test_parallelism_queue_setup_teardown_and_finish_time():
    jobs = [
        job(
            steps=[
                step("Set up job", 5),
                step("Run actions/checkout@v6", 6),
                step("Run actions/setup-python@v6", 7),
                step("Install", 8),
                step("Run unit tests", 12),
                step("Post Run actions/checkout@v6", 28),
            ]
        ),
        job("windows", start=25, end=37),
        job("publish", created=37, start=39, end=47),
        {"name": "unused", "conclusion": "skipped"},
    ]
    report = ci_timing.analyze({"jobs": jobs})
    assert report["wallMs"] == 47000
    assert report["runnerMs"] == 45000
    assert report["criticalPath"] == ["windows", "publish"]
    assert "estimated" in report["criticalPathSource"]
    assert report["finishingJobs"] == ["publish"]
    linux, windows, publish = report["jobs"]
    assert linux["setupMs"] == 7000 and linux["executionMs"] == 16000 and linux["cleanupMs"] == 2000
    assert linux["queueMs"] == 5000 and windows["queueMs"] == 25000 and publish["queueMs"] == 2000
    assert windows["setupMs"] is None and windows["executionMs"] is None
    assert "windows -> publish" in ci_timing.render(report)


def test_explicit_dependencies_override_timestamp_estimates():
    jobs = [
        job("a", end=25, needs=[]),
        job("b", end=26, needs=[]),
        job("unrelated", end=35, needs=[]),
        job("release", created=35, start=36, end=44, needs=["a", "b"]),
    ]
    data = ci_timing.analyze({"jobs": jobs})
    assert data["criticalPath"] == ["b", "release"] and data["criticalPathSource"] == "dependencies"
    assert data["wallMs"] == 44000 and data["runnerMs"] > data["wallMs"]


def test_no_invented_queue_or_dependency_when_queue_information_is_missing():
    first = job("a", end=29)
    second = job("b", start=30, end=50)
    del second["created_at"]
    data = ci_timing.analyze({"jobs": [first, second]})
    assert data["jobs"][1]["queueMs"] is None
    assert data["criticalPath"] == ["b"]


def test_offline_compare_paginated_jobs_and_output_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ci_timing, "run_command", lambda *a: pytest.fail("offline invoked gh"))
    current = tmp_path / "jobs.json"
    current.write_text(
        json.dumps([{"total_count": 2, "jobs": [job(start=10, end=35)]}, {"total_count": 2, "jobs": [job("windows")]}])
    )
    previous = tmp_path / "previous.json"
    previous.write_text(json.dumps({"jobs": [job(), job("old")]}))
    out = tmp_path / "report.json"
    assert main(["ci-timing", str(current), "--compare", str(previous), "--format", "json", "--output", str(out)]) == 0
    diff = json.loads(out.read_text())["comparison"]
    assert diff["wallDeltaMs"] == 5000 and diff["runnerDeltaMs"] == 0
    assert diff["jobDeltas"][0]["queueMs"] == 5000
    assert diff["added"] == ["windows"] and diff["removed"] == ["old"]


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"jobs": []},
        {"jobs": [None]},
        {"jobs": [job(), dict(job(), run_id=2)]},
        {"total_count": 2, "jobs": [job()]},
        {"jobs": [job(start=31)]},
        {"jobs": [job(needs=["absent"])]},
        {"jobs": [dict(job(), status="queued")]},
        {"jobs": [dict(job(), started_at=None)]},
        {"jobs": [dict(job(), completed_at="2026-01-01T00:00:00")]},
    ],
)
def test_bad_or_incomplete_data(tmp_path, data, capsys):
    path = tmp_path / "input"
    path.write_text(json.dumps(data))
    assert main(["ci-timing", str(path)]) == 2
    assert "could not analyze" in capsys.readouterr().err


def test_github_fetch_and_previous_similar_run(tmp_path, capsys, monkeypatch):
    requests = []

    def gh(args, cwd, timeout):
        assert args[:2] == ["gh", "api"] and cwd == tmp_path.resolve()
        requests.append(args[-1])
        endpoint = args[-1]
        if "/jobs?" in endpoint:
            assert args[2:-1] == ["--paginate"]
            current = "runs/5/" in endpoint
            a = dict(job(end=40 if current else 30), run_id=5 if current else 2)
            b = dict(job("windows"), run_id=a["run_id"])
            pages = [json.dumps({"total_count": 2, "jobs": [row]}, indent=2) for row in (a, b)]
            return CommandResult(args, "\n".join(pages), "", 0, 1)
        elif "/workflows/" in endpoint:
            data = {
                "workflow_runs": [
                    dict(id=4, run_number=4, event="push", conclusion="success"),
                    dict(id=3, run_number=3, event="pull_request", conclusion="failure"),
                    dict(id=2, run_number=2, event="pull_request", conclusion="success"),
                ]
            }
        else:
            data = {"workflow_id": 17, "event": "pull_request", "run_number": 5}
        return CommandResult(args, json.dumps(data), "", 0, 10)

    monkeypatch.setattr(ci_timing, "run_command", gh)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    assert main(["-C", str(tmp_path), "ci-timing", "--run", "5", "--compare-previous"]) == 0
    text = capsys.readouterr().out
    assert "Change from run 2" in text and "+10.00s" in text
    assert len(requests) == 4 and "/runs/2/jobs" in requests[-1]


def test_cli_rejects_invalid_options_and_gh_failures(monkeypatch, capsys):
    for args in ([], ["x", "--run", "5"], ["x", "--compare-previous"]):
        with pytest.raises(SystemExit):
            main(["ci-timing", *args])
    monkeypatch.setattr(ci_timing, "run_command", lambda *a: CommandResult([], "", "access denied", 1, 1))
    assert main(["ci-timing", "--repo", "org/project", "--run", "1"]) == 2
    assert "access denied" in capsys.readouterr().err
    assert main(["ci-timing", "--repo", "../repo", "--run", "1"]) == 2


def test_measured_steps_parallelism_and_queue():
    steps = [dict(step("test", 6), completed_at=stamp(20)), step("incomplete", 20)]
    rows = [job("a", steps=steps), job("b", start=10), job("c", created=30, start=30, end=40)]
    report = ci_timing.analyze({"jobs": [{"conclusion": "skipped"}, *rows]})
    assert report["peakParallelJobs"] == 2
    assert report["longestQueue"] == {"name": "b", "durationMs": 10000}
    assert report["slowestSteps"] == [{"job": "a", "name": "test", "durationMs": 14000}]
    assert "14.00s  a / test" in ci_timing.render(report)
    steps[0]["completed_at"] = stamp(1)
    with pytest.raises(ValueError, match="step timestamps"):
        ci_timing.analyze({"jobs": rows})


def test_wall_budget_is_inclusive_and_outputs_report(tmp_path, capsys):
    path = tmp_path / "jobs.json"
    path.write_text(json.dumps({"jobs": [job()]}))
    args = ["ci-timing", str(path), "--max-wall-seconds"]
    assert main([*args, "30"]) == 0
    assert "budget 30.00s met" in capsys.readouterr().out
    assert main([*args, "29", "--format", "json"]) == 1
    assert json.loads(capsys.readouterr().out)["budget"] == {"maxWallMs": 29000, "exceeded": True}
    with pytest.raises(SystemExit):
        main([*args, "0"])


def test_partial_reruns_keep_completed_work_without_negative_queue_times():
    copied = job("windows", created=30, start=1, end=10, run_attempt=2)
    report = ci_timing.analyze({"jobs": [copied, job("mac", created=30, start=32, end=40, run_attempt=2)]})
    assert report["jobs"][0]["queueMs"] is None
    assert report["jobs"][1]["queueMs"] == 2000
    assert report["runnerMs"] == 17000
    assert report["wallMs"] == 39000
    for override in ({"run_attempt": 1}, {"completed_at": stamp(0)}, {"created_at": stamp(5)}):
        with pytest.raises(ValueError, match="timestamps out of order"):
            ci_timing.analyze({"jobs": [{**copied, **override}]})
