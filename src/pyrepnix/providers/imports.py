"""Opt-in test imports. This provider is never part of audit or the default suite."""

from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.catalog import _python
from pyrepnix.runners.command import run_command

# Pass all paths as argv. -I excludes inherited PYTHONPATH, the user site and implicit cwd.
_IMPORT = """import importlib.util, sys
path, name, *search = sys.argv[1:]
sys.path[:0] = search
spec = importlib.util.spec_from_file_location(name, path)
module = importlib.util.module_from_spec(spec)
sys.modules[name] = module
try:
    spec.loader.exec_module(module)
except SystemExit as exc:
    raise ImportError('module exited during import') from exc
"""


def test_modules(files: list[str]) -> list[str]:
    return [f for f in files if f.endswith(".py") and (Path(f).name.startswith("test") or f.endswith("_test.py"))]


def _module_name(path: Path, root: Path) -> str:
    parts = [path.stem]
    parent = path.parent
    while parent != root and (parent / "__init__.py").is_file():
        parts.insert(0, parent.name)
        parent = parent.parent
    return ".".join(parts)


def _isolated_imports(inp: RunInput) -> Outcome:
    root = inp.ctx.root
    cwd = root / inp.config.import_cwd
    search = [root / p for p in inp.config.import_path] + [cwd]
    for directory in search:
        if not directory.is_dir() or not directory.resolve().is_relative_to(root):
            return Outcome(error=f"Expected an import directory inside the repository: {directory}")
    if not inp.paths:
        return Outcome(error="No matching test modules to import.")
    outcome = Outcome()
    python = _python(inp.ctx)
    for rel in inp.paths:
        path = root / rel
        args = [python, "-I", "-X", "utf8", "-c", _IMPORT, str(path), _module_name(path, root), *map(str, search)]
        result = run_command(args, cwd, inp.timeout)
        outcome.commands.append(result)
        if result.spawn_error or result.timed_out:
            outcome.error = f"Could not import {rel}: {result.spawn_error or 'timed out'}"
            return outcome
        if result.exit_code:
            replay = ["pyrepnix", "check", "tests", f"--isolated-imports={rel}"]
            command = subprocess.list2cmdline(replay) if os.name == "nt" else shlex.join(replay)
            outcome.findings.append(
                Finding(
                    "isolated-imports",
                    "tests",
                    "import-failed",
                    "error",
                    f"Import failed. Reproduce with {command}\n{result.output.strip()[-2000:]}",
                    file=rel,
                    metadata={"reproduce": replay, "cwd": inp.config.import_cwd},
                )
            )
    outcome.message = f"Imported {len(inp.paths) - len(outcome.findings)} of {len(inp.paths)} modules in isolation."
    return outcome


ISOLATED_IMPORTS = Provider(
    "isolated-imports",
    "Isolated imports",
    "tests",
    (),
    None,
    "Import each test module in a clean interpreter.",
    "",
    _isolated_imports,
)
