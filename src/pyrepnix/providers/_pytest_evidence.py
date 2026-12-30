"""Standalone pytest plugin copied to the private run directory. No pyrepnix import needed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

_ROOT = Path(__file__).parent
_properties: set[str] = set()
_recorded: set[str] = set()


def pytest_sessionstart() -> None:
    (_ROOT / "started").touch()


def pytest_runtest_setup(item: Any) -> None:
    if getattr(getattr(item, "obj", None), "is_hypothesis_test", False):
        _properties.add(item.nodeid)


def pytest_runtest_logreport(report: Any) -> None:
    # A collected or skipped test alone cannot satisfy an execution requirement.
    if report.when != "call" or report.skipped:
        return
    for marker in ("executed", "property") if report.nodeid in _properties else ("executed",):
        if marker not in _recorded:
            (_ROOT / marker).touch()
            _recorded.add(marker)
