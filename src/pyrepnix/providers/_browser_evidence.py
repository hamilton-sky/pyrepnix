"""Standalone pytest observer copied into a private execution directory."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).parent
_browser_calls: set[str] = set()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: Any) -> None:
    # Names such as "page" alone are insufficient: a fixture can be a fake,
    # a string, or a static HTML parser. Require a live Playwright API object
    # among the fixtures actually populated for this call (including indirect
    # dependencies of project-owned fixtures).
    api = importlib.import_module("playwright.sync_api")
    classes = (api.Browser, api.BrowserContext, api.Page)
    if any(isinstance(value, classes) for value in getattr(item, "funcargs", {}).values()):
        _browser_calls.add(item.nodeid)


def pytest_runtest_logreport(report: Any) -> None:
    if report.when == "call" and not report.skipped and report.nodeid in _browser_calls:
        (_ROOT / "browser-executed").touch()
