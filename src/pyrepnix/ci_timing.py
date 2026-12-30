"""Analyze completed Actions job timelines, from a local export or an explicit gh request."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pyrepnix.runners.command import run_command

Row = dict[str, Any]
SETUP = re.compile(
    r"^(?:set up job|setup\b|set up\b|checkout\b|install(?:$| dependencies| tools| dev)|"
    r"(?:run )?actions/(?:checkout|setup-|cache|download-artifact)|"
    r"(?:run )?(?:python[\d.]* -m )?(?:pip[\d.]* install|uv sync|uv pip install))",
    re.I,
)
POST = re.compile(r"^(?:Post |Complete job$)", re.I)


def _ms(value: object) -> int:
    if not isinstance(value, str):
        raise ValueError("missing timestamp")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("expected timezone-aware timestamps")
    return round(dt.timestamp() * 1000)


def _phases(job: Row, start: int, end: int) -> tuple[int | None, int | None, int | None]:
    """Partition runner time into leading setup, work and trailing cleanup."""
    steps = job.get("steps")
    if not isinstance(steps, list) or not steps:
        return None, None, None
    work = None
    cleanup = end
    timed = False
    for step in steps:
        if not isinstance(step, dict) or step.get("conclusion") == "skipped":
            continue
        if not step.get("started_at"):
            return None, None, None
        when = max(start, min(_ms(step["started_at"]), end))
        timed = True
        name = str(step.get("name", ""))
        if POST.match(name):
            cleanup = when
            break
        if work is None and not SETUP.match(name):
            work = when
    if not timed:
        return None, None, None
    if work is None:
        work = cleanup
    if work > cleanup:
        raise ValueError("steps are out of order")
    return work - start, cleanup - work, end - cleanup


@dataclass
class Job:
    name: str
    created: int | None
    start: int
    end: int
    needs: list[str] | None
    report: Row

    @classmethod
    def parse(cls, row: Row) -> Job:
        name = row.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("expected a job name")
        start, end = _ms(row.get("started_at")), _ms(row.get("completed_at"))
        created = _ms(row["created_at"]) if row.get("created_at") else None
        # Partial Actions reruns copy completed jobs into a new attempt with a
        # fresh creation timestamp. Their original queue duration is unavailable.
        attempt = row.get("run_attempt")
        if type(attempt) is int and attempt > 1 and created is not None and end < created:
            created = None
        if end < start or (created is not None and start < created):
            raise ValueError(f"timestamps out of order for {name}")
        setup, execution, cleanup = _phases(row, start, end)
        needs = row.get("needs")
        if needs is not None and (not isinstance(needs, list) or not all(isinstance(s, str) for s in needs)):
            raise ValueError("needs must be a list of job names")
        return cls(
            name,
            created,
            start,
            end,
            needs,
            {
                "name": name,
                "conclusion": row.get("conclusion"),
                "queueMs": start - created if created is not None else None,
                "runnerMs": end - start,
                "setupMs": setup,
                "executionMs": execution,
                "cleanupMs": cleanup,
            },
        )


def _critical_path(jobs: list[Job]) -> tuple[list[str], str]:
    # The jobs API omits needs. A job created just after another finishes may
    # depend on it. Never turn a long runner queue into a dependency edge.
    last = max(jobs, key=lambda j: j.end)
    path = [last.name]
    source = "dependencies"
    while True:
        if last.needs is None:
            source = "estimated from timestamps"
            if last.created is None:
                break
            upstream = [j for j in jobs if 0 <= last.created - j.end <= 5000 and j.end < last.end]
        else:
            upstream = [j for j in jobs if j.name in last.needs and j.end <= last.start and j.end < last.end]
            if len(upstream) != len(last.needs):
                raise ValueError(f"unknown or inconsistent dependencies for {last.name}")
        if not upstream:
            break
        last = max(upstream, key=lambda j: j.end)
        path.append(last.name)
    return list(reversed(path)), source


def _bottlenecks(jobs: list[Job], rows: list[Row]) -> Row:
    """Report actual runner overlap and measured steps separately from inferred phases."""
    events = [(t, delta) for j in jobs if j.end > j.start for t, delta in ((j.start, 1), (j.end, -1))]
    peak = active = 0
    for _, delta in sorted(events):  # retire jobs before counting starts at the same instant
        active += delta
        peak = max(peak, active)

    steps: list[Row] = []
    for job, row in zip(jobs, rows, strict=True):
        if not isinstance(row.get("steps"), list):
            continue
        for step in row["steps"]:
            if not isinstance(step, dict) or step.get("conclusion") == "skipped":
                continue
            if not step.get("started_at") or not step.get("completed_at"):
                continue
            start, end = _ms(step["started_at"]), _ms(step["completed_at"])
            if end < start:
                raise ValueError(f"step timestamps out of order for {job.name}")
            steps.append({"job": job.name, "name": step.get("name"), "durationMs": end - start})
    queues = [(j.start - j.created, j.name) for j in jobs if j.created is not None]
    return {
        "peakParallelJobs": peak,
        "longestQueue": {"name": max(queues)[1], "durationMs": max(queues)[0]} if queues else None,
        "slowestSteps": sorted(steps, key=lambda step: step["durationMs"], reverse=True)[:5],
    }


def analyze(data: Row) -> Row:
    rows = data.get("jobs")
    if not isinstance(rows, list) or any(not isinstance(j, dict) for j in rows):
        raise ValueError("expected a GitHub Actions jobs response")
    if data.get("total_count", len(rows)) != len(rows):
        raise ValueError("incomplete job list, export all pages with gh api --paginate")
    for key in ("run_id", "run_attempt", "head_sha"):
        if len({row.get(key) for row in rows if row.get(key) is not None}) > 1:
            raise ValueError("jobs must belong to one run and attempt")
    jobs = []
    completed = [row for row in rows if row.get("conclusion") != "skipped"]
    for row in completed:
        if row.get("status", "completed") != "completed":
            raise ValueError("wait for the workflow to finish before analyzing it")
        jobs.append(Job.parse(row))
    if not jobs:
        raise ValueError("no completed jobs to analyze")
    start = min(j.created if j.created is not None else j.start for j in jobs)
    end = max(j.end for j in jobs)
    path, source = _critical_path(jobs)
    return {
        "schemaVersion": 1,
        "kind": "pyrepnix-ci-timing",
        "runId": rows[0].get("run_id"),
        "workflow": rows[0].get("workflow_name"),
        "revision": rows[0].get("head_sha"),
        "wallMs": end - start,
        **_bottlenecks(jobs, completed),
        "runnerMs": sum(j.end - j.start for j in jobs),
        "finishingJobs": [j.name for j in jobs if j.end == end],
        "criticalPath": path,
        "criticalPathSource": source,
        "jobs": [j.report for j in jobs],
    }


def compare(current: Row, previous: Row) -> Row:
    if current["workflow"] and previous["workflow"] and current["workflow"] != previous["workflow"]:
        raise ValueError("choose runs from the same workflow")
    prior = {j["name"]: j for j in previous["jobs"]}
    if len(prior) != len(previous["jobs"]) or len({j["name"] for j in current["jobs"]}) != len(current["jobs"]):
        raise ValueError("comparison needs unique job names")
    deltas = []
    for job in current["jobs"]:
        if job["name"] not in prior:
            continue
        before = prior[job["name"]]
        diff = {
            key: job[key] - before[key] if job[key] is not None and before[key] is not None else None
            for key in ("queueMs", "setupMs", "executionMs", "runnerMs")
        }
        deltas.append({"name": job["name"], **diff})
    if not deltas:
        raise ValueError("no matching jobs to compare")
    return {
        "previousRunId": previous["runId"],
        "wallDeltaMs": current["wallMs"] - previous["wallMs"],
        "runnerDeltaMs": current["runnerMs"] - previous["runnerMs"],
        "jobDeltas": deltas,
        "added": sorted({j["name"] for j in current["jobs"]} - prior.keys()),
        "removed": sorted(prior.keys() - {j["name"] for j in current["jobs"]}),
    }


def _pages(data: Any) -> Row:
    if isinstance(data, dict):
        return data
    if (
        isinstance(data, list)
        and data
        and all(isinstance(page, dict) and isinstance(page.get("jobs"), list) for page in data)
    ):
        jobs = [job for page in data for job in page["jobs"]]
        return {"jobs": jobs, "total_count": data[0].get("total_count", len(jobs))}
    raise ValueError("expected a GitHub Actions jobs response or pages")


def _decode_pages(text: str) -> Row:
    # gh api --paginate emits consecutive JSON values. Also accept --slurp arrays.
    decoder = json.JSONDecoder()
    pages = []
    pos = 0
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
            continue
        value, pos = decoder.raw_decode(text, pos)
        pages.append(value)
    return _pages(pages[0] if len(pages) == 1 else pages)


def _api(root: Path, endpoint: str, *, paginate: bool = False) -> Row:
    flags = ["--paginate"] if paginate else []
    result = run_command(["gh", "api", *flags, endpoint], root, 60)
    if result.exit_code != 0:
        raise ValueError(
            result.spawn_error or ("gh timed out" if result.timed_out else result.stderr[-500:] or "gh failed")
        )
    return _decode_pages(result.stdout)


def github_report(root: Path, repo: str, run_id: int, previous: bool) -> Row:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or ".." in repo or run_id <= 0:
        raise ValueError("expected --repo OWNER/REPO and a positive run id")
    base = f"repos/{repo}/actions"
    report = analyze(_api(root, f"{base}/runs/{run_id}/jobs?per_page=100", paginate=True))
    if previous:
        run = _api(root, f"{base}/runs/{run_id}")
        workflow = int(run["workflow_id"])
        recent = _api(root, f"{base}/workflows/{workflow}/runs?status=completed&per_page=30")
        for candidate in recent["workflow_runs"]:
            if (
                candidate["event"] == run["event"]
                and candidate["conclusion"] == "success"
                and candidate["run_number"] < run["run_number"]
                and (run["event"] == "pull_request" or candidate["head_branch"] == run["head_branch"])
            ):
                prior = github_report(root, repo, int(candidate["id"]), False)
                try:
                    report["comparison"] = compare(report, prior)
                except ValueError as error:
                    report["comparisonUnavailable"] = str(error)
                break
    return report


def from_file(path: Path) -> Row:
    return analyze(_decode_pages(path.read_text(encoding="utf-8-sig")))


def _seconds(ms: int | None, signed: bool = False) -> str:
    if ms is None:
        return "unknown"
    return f"{ms / 1000:+.2f}s" if signed else f"{ms / 1000:.2f}s"


def render(report: Row) -> str:
    lines = [
        f"Elapsed {_seconds(report['wallMs'])}  Sum of runner times {_seconds(report['runnerMs'])}",
        f"Last to finish: {', '.join(report['finishingJobs'])}",
        f"Critical path ({report['criticalPathSource']}): {' -> '.join(report['criticalPath'])}",
        "",
        "    Queue     Setup   Execute   Cleanup    Runner  Job",
    ]
    for row in report["jobs"]:
        fields = ("queueMs", "setupMs", "executionMs", "cleanupMs", "runnerMs")
        lines.append("".join(f"{_seconds(row[key]):>10}" for key in fields) + f"  {row['name']}")
    lines.append(f"Peak parallel jobs: {report['peakParallelJobs']}")
    if queue := report["longestQueue"]:
        lines.append(f"Longest queue: {_seconds(queue['durationMs'])}  {queue['name']}")
    if report["slowestSteps"]:
        lines.append("Slowest measured steps:")
        for step in report["slowestSteps"]:
            lines.append(f"  {_seconds(step['durationMs'])}  {step['job']} / {step['name']}")
    if budget := report.get("budget"):
        status = "exceeded" if budget["exceeded"] else "met"
        lines.append(f"Elapsed time budget {_seconds(budget['maxWallMs'])} {status}")
    if reason := report.get("comparisonUnavailable"):
        lines.append(f"Comparison unavailable: {reason}")
    if diff := report.get("comparison"):
        lines += [
            "",
            f"Change from run {diff['previousRunId'] or 'in file'}  "
            f"elapsed {_seconds(diff['wallDeltaMs'], True)}  runner total {_seconds(diff['runnerDeltaMs'], True)}",
        ]
        for row in diff["jobDeltas"]:
            lines.append(
                f"  {row['name']}  queue {_seconds(row['queueMs'], True)}  "
                f"setup {_seconds(row['setupMs'], True)}  execute {_seconds(row['executionMs'], True)}"
            )
        for field in ("added", "removed"):
            if diff[field]:
                lines.append(f"  {field.title()} jobs: {', '.join(diff[field])}")
    return "\n".join(lines)
