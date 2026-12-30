"""Shared handling for local regression reference and measurement files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class RegressionError(Exception):
    """The reference or measured data could not be used safely."""


def inside(root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not relative.strip() or "\0" in relative:
        raise RegressionError(f"Expected a repository-relative path: {relative!r}")
    candidate = root / path
    try:
        if candidate.resolve().is_relative_to(root.resolve()):
            return candidate
    except (OSError, RuntimeError) as error:
        raise RegressionError(f"Could not resolve {relative}: {error}") from error
    raise RegressionError(f"Path leaves the repository: {relative}")


def read_json(path: Path) -> Any:
    try:
        if not path.is_file():
            raise RegressionError(f"Missing or unreadable JSON file: {path.name}")
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RegressionError(f"Could not read {path.name}: {error}") from error
