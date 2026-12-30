"""Isolated test imports and read-only suggestions for missing search paths."""

from __future__ import annotations

import ast
import json
import os
import shlex
import subprocess
from collections import defaultdict
from pathlib import Path

from pyrepnix.config.settings import Config, ImportSuite
from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.providers.execution import _python
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.repository.scopes import scope_of
from pyrepnix.runners.command import run_command

# -I excludes inherited PYTHONPATH, the user site and implicit cwd. Return the
# exception type and ImportError.name separately from the traceback and user output.
_IMPORT = """import importlib.util, json, sys, traceback
path, name, *search = sys.argv[1:]
sys.path[:0] = search
spec = importlib.util.spec_from_file_location(name, path)
module = importlib.util.module_from_spec(spec)
sys.modules[name] = module
try:
    spec.loader.exec_module(module)
except (Exception, SystemExit) as exc:
    traceback.print_exc()
    missing = exc.name if isinstance(exc, ImportError) else None
    print("PYREPNIX_IMPORT=" + json.dumps([type(exc).__name__, missing]), file=sys.stderr)
    sys.exit(1)
"""


def select_modules(ctx: RepositoryContext, config: Config, target: str) -> dict[ImportSuite, list[str]]:
    prefix = Path(target)
    if prefix.anchor or ".." in prefix.parts:
        return {}
    selected = defaultdict(list)
    for file in ctx.test_files:
        path = Path(file)
        if (
            file.endswith(".py")
            and (path.name.startswith("test") or file.endswith("_test.py"))
            and path.is_relative_to(prefix)
            and config.mode("tests", scope_of(file, ctx.scopes)) != "off"
        ):
            selected[config.suite_for(file)].append(file)
    return dict(selected)


def directory_error(root: Path, directory: str) -> str | None:
    path = root / directory
    if not path.is_dir() or not path.resolve().is_relative_to(root):
        return f"Expected a directory inside the repository: {directory}"
    return None


def _module_name(path: Path, root: Path) -> str:
    parts = [path.stem]
    parent = path.parent
    while parent != root and (parent / "__init__.py").is_file():
        parts.insert(0, parent.name)
        parent = parent.parent
    return ".".join(parts)


def _roots(ctx: RepositoryContext, config: Config, suite: ImportSuite) -> dict[str, set[str]]:
    """Index importable names. Never suggest a helper owned by a different suite."""
    roots: dict[str, set[str]] = defaultdict(set)
    default = config.suite_for(".")
    for file in ctx.files:
        if not file.endswith(".py") or config.suite_for(file) not in (suite, default):
            continue
        path = Path(file)
        roots[path.stem].add(path.parent.as_posix())
        for parent in path.parents:
            if parent.name.isidentifier():
                roots[parent.name].add(parent.parent.as_posix())
    return roots


def _candidates(roots: dict[str, set[str]], suite: ImportSuite, file: str, name: str) -> list[str]:
    possible = roots.get(name.partition(".")[0], set())
    if possible.intersection((*suite.paths, suite.cwd)):
        return []
    # When multiple suites contain helpers.py, prefer the module's own directory.
    local = Path(file).parent.as_posix()
    return [local] if local in possible else sorted(possible)


def suggestions(ctx: RepositoryContext, config: Config, suite: ImportSuite, files: list[str]) -> dict[str, list[str]]:
    """Parse imports without loading modules or running any project code."""
    roots = _roots(ctx, config, suite)
    proposed: dict[str, set[str]] = defaultdict(set)
    for file in files:
        path = ctx.root / file
        try:
            if not path.is_file() or not path.resolve().is_relative_to(ctx.root) or path.stat().st_size > 1024 * 1024:
                continue
            tree = ast.parse(path.read_bytes())
        except (SyntaxError, OSError, ValueError, RecursionError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names = [node.module]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                for candidate in _candidates(roots, suite, file, name):
                    proposed[candidate].add(name)
    return {key: sorted(names) for key, names in sorted(proposed.items())}


def _failure(output: str) -> tuple[str, str | None, str]:
    body, marker, payload = output.rpartition("PYREPNIX_IMPORT=")
    if marker:
        try:
            kind, name = json.loads(payload)
            if isinstance(kind, str) and (name is None or isinstance(name, str)):
                return kind, name, body
        except (TypeError, ValueError):
            pass
    return "ProcessError", None, output


def _isolated_imports(inp: RunInput) -> Outcome:
    if not inp.paths:
        return Outcome(error="No matching test modules to import.")
    root = inp.ctx.root
    suite = inp.config.suite_for(inp.paths[0])
    cwd = root / suite.cwd
    search = [root / p for p in suite.paths] + [cwd]
    roots = _roots(inp.ctx, inp.config, suite)
    outcome = Outcome()
    python = _python(inp.ctx)
    for rel in inp.paths:
        path = root / rel
        if not path.resolve().is_relative_to(root):
            outcome.error = f"Test module outside the repository: {rel}"
            return outcome
        args = [python, "-I", "-X", "utf8", "-c", _IMPORT, str(path), _module_name(path, root), *map(str, search)]
        result = run_command(args, cwd, inp.timeout)
        outcome.commands.append(result)
        if result.spawn_error or result.timed_out:
            outcome.error = f"Could not import {rel}: {result.spawn_error or 'timed out'}"
            return outcome
        if result.exit_code:
            kind, missing, detail = _failure(result.output)
            candidates = _candidates(roots, suite, rel, missing) if missing else []
            replay = ["pyrepnix", "check", "tests", f"--isolated-imports={rel}"]
            command = subprocess.list2cmdline(replay) if os.name == "nt" else shlex.join(replay)
            outcome.findings.append(
                Finding(
                    "isolated-imports",
                    "tests",
                    "import-failed",
                    "error",
                    f"Import failed. Reproduce with {command}\n{detail.strip()[-2000:]}",
                    file=rel,
                    metadata={
                        "reproduce": replay,
                        "cwd": suite.cwd,
                        "exception": kind,
                        "module": missing,
                        "candidatePaths": candidates,
                    },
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
