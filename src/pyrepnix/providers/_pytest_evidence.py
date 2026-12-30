"""Standalone pytest plugin copied to the private run directory. No pyrepnix import needed."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).parent
_recorded: set[str] = set()
_items: dict[str, tuple[str, bool]] = {}
_recorded_paths: set[tuple[str, bool]] = set()


def pytest_sessionstart() -> None:
    (_ROOT / "started").touch()


def pytest_runtest_setup(item: Any) -> None:
    _items[item.nodeid] = (str(item.path), bool(getattr(getattr(item, "obj", None), "is_hypothesis_test", False)))


def pytest_runtest_logreport(report: Any) -> None:
    if report.when == "teardown":
        _items.pop(report.nodeid, None)
    # A collected or skipped test alone cannot satisfy an execution requirement.
    if report.when != "call" or report.skipped:
        return
    observed = _items.get(report.nodeid)
    if observed is not None and observed not in _recorded_paths:
        with (_ROOT / f"calls-{os.getpid()}.jsonl").open("a", encoding="utf-8") as evidence:
            evidence.write(json.dumps(observed) + "\n")
        _recorded_paths.add(observed)
    for marker in ("executed", "property") if observed and observed[1] else ("executed",):
        if marker not in _recorded:
            (_ROOT / marker).touch()
            _recorded.add(marker)
