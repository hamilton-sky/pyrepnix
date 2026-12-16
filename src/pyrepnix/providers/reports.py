"""Structured test evidence. Never derive counts from a command's console output."""

from __future__ import annotations

import json
import stat
import xml.etree.ElementTree as ET
from pathlib import Path

from pyrepnix.core.models import TestCounts

MAX_REPORT_BYTES = 32 * 1024 * 1024


def report_stamp(root: Path, path: Path) -> tuple[int, int, int, int] | None:
    if not path.resolve().is_relative_to(root) or path.is_symlink():
        raise ValueError("expected a regular file inside the repository")
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("expected a regular file")
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def _junit(text: str) -> TestCounts:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError("DTD and entity declarations are not supported")
    root = ET.fromstring(text)  # noqa: S314 - bounded UTF-8 input with DTDs disabled
    for elem in root.iter():
        elem.tag = elem.tag.rsplit("}", 1)[-1]
    if root.tag not in ("testsuites", "testsuite"):
        raise ValueError("expected a JUnit testsuite or testsuites")

    def tally(suite: ET.Element) -> TestCounts:
        # Count leaf cases once, even when parent suites repeat child totals.
        cases = suite.findall("testcase")
        children = [tally(child) for child in suite if child.tag in ("testsuite", "testsuites")]
        if not cases and not children and "tests" in suite.attrib:
            total = int(suite.attrib["tests"])
            failed, errors, skipped = (int(suite.get(key, "0")) for key in ("failures", "errors", "skipped"))
            return TestCounts(total, total - failed - errors - skipped, failed, errors, skipped)
        outcomes = []
        for case in cases:
            kinds = {node.tag for node in case} & {"failure", "error", "skipped"}
            if len(kinds) > 1:
                raise ValueError("conflicting JUnit case outcomes")
            outcomes.append(next(iter(kinds), "passed"))
        counts = TestCounts(
            len(cases) + sum(c.collected for c in children),
            outcomes.count("passed") + sum(c.passed for c in children),
            outcomes.count("failure") + sum(c.failed for c in children),
            outcomes.count("error") + sum(c.errored for c in children),
            outcomes.count("skipped") + sum(c.skipped for c in children),
        )
        for key, actual in (
            ("tests", counts.collected),
            ("failures", counts.failed),
            ("errors", counts.errored),
            ("skipped", counts.skipped),
        ):
            if key in suite.attrib and int(suite.attrib[key]) != actual:
                raise ValueError(f"inconsistent JUnit {key} count")
        return counts

    return tally(root)


def read_counts(path: Path) -> TestCounts:
    with path.open("rb") as report:
        raw = report.read(MAX_REPORT_BYTES + 1)
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError("report exceeds 32 MiB")
    text = raw.decode("utf-8-sig")
    if path.suffix.lower() == ".xml":
        try:
            return _junit(text)
        except ET.ParseError as error:
            raise ValueError(f"invalid XML ({error})") from error
    data = json.loads(text)
    if not isinstance(data, dict) or not all(
        k in data for k in ("collected", "passed", "failed", "errored", "skipped")
    ):
        raise ValueError("expected collected, passed, failed, errored and skipped counts")
    return TestCounts(data["collected"], data["passed"], data["failed"], data["errored"], data["skipped"])
