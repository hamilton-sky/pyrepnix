"""Line-oriented diagnostics for editor problem matchers and quickfix lists."""

from __future__ import annotations

from pathlib import Path, PureWindowsPath

from pyrepnix.check import HealthRun
from pyrepnix.core.categories import category_label
from pyrepnix.core.redaction import redact_text

PROBLEM_PATTERN = r"^([^:]+):([1-9][0-9]*):([1-9][0-9]*): (error|warning|info): (.*)$"


def _local_path(root: Path, value: str | None) -> str | None:
    if not value or not value.isprintable() or redact_text(value) != value:
        return None
    # Provider paths normally use repository-relative POSIX separators.
    if PureWindowsPath(value).drive and not Path(value).is_absolute():
        return None
    try:
        root = root.resolve()
        candidate = root / value
        if not candidate.exists():
            candidate = root / value.replace("\\", "/")
        relative = candidate.resolve().relative_to(root).as_posix()
    except (OSError, ValueError, RuntimeError):
        return None
    if relative == "." or ":" in relative or not relative.isprintable():
        return None
    return relative if redact_text(relative) == relative else None


def _anchor(run: HealthRun, scope: str | None) -> str:
    for prefix in (scope or ".", "."):
        for name in (
            "pyrepnix.toml",
            "pyproject.toml",
            "setup.cfg",
            "setup.py",
            "pytest.ini",
            "tox.ini",
            "ruff.toml",
            ".ruff.toml",
            "mypy.ini",
            "hatch.toml",
            ".coveragerc",
            "Pipfile",
            ".pre-commit-config.yaml",
            "requirements.txt",
        ):
            candidate = _local_path(run.ctx.root, f"{prefix}/{name}")
            if candidate and (run.ctx.root / candidate).is_file():
                return candidate
    return "pyproject.toml"


def _position(value: int | None) -> int:
    return value if type(value) is int and value > 0 else 1


def _message(value: str) -> str:
    # Flatten multiline and nonprinting diagnostics before delivering to editors.
    cleaned = " ".join("".join(char if char.isprintable() else " " for char in redact_text(value)).split())
    return redact_text(cleaned)


def render_editor(run: HealthRun, *, only_new: bool = False) -> str:
    """Produce sorted, repository-relative diagnostics, one physical line per diagnostic."""
    diagnostics: list[tuple[str, int, int, str, str]] = []
    for result in run.results:
        for finding in result.visible_findings(only_new):
            path = _local_path(run.ctx.root, finding.file)
            if path:
                line, column = _position(finding.line), _position(finding.column)
            else:
                path, line, column = _anchor(run, finding.scope or result.scope), 1, 1
            diagnostics.append((path, line, column, finding.severity, _message(finding.message)))
        if result.status == "error" or (result.status in ("fail", "warn") and not result.findings):
            severity = "warning" if result.status == "warn" else "error"
            message = result.message or result.reason or f"{result.name} reported {result.status}."
            diagnostics.append((_anchor(run, result.scope), 1, 1, severity, _message(f"{result.name}: {message}")))
    for entry in run.missing_required:
        category, _, scope = entry.partition("@")
        where = f" in {scope}" if scope else ""
        message = (
            f"{category_label(category)} is required{where} but has no verified check evidence. Run pyrepnix audit."
        )
        diagnostics.append((_anchor(run, scope), 1, 1, "error", _message(message)))
    return "\n".join(
        f"{path}:{line}:{column}: {severity}: {message}"
        for path, line, column, severity, message in sorted(diagnostics)
    )


def vscode_tasks() -> dict[str, object]:
    """Return a complete VS Code tasks.json using a process task."""
    return {
        "version": "2.0.0",
        "tasks": [
            {
                "label": "pyrepnix: check",
                "type": "process",
                "command": "pyrepnix",
                "args": ["check", "--format", "editor"],
                "options": {"cwd": "${workspaceFolder}"},
                "group": "test",
                "problemMatcher": {
                    "owner": "pyrepnix",
                    "source": "pyrepnix",
                    "fileLocation": ["relative", "${workspaceFolder}"],
                    "pattern": {
                        "regexp": PROBLEM_PATTERN,
                        "file": 1,
                        "line": 2,
                        "column": 3,
                        "severity": 4,
                        "message": 5,
                    },
                },
            }
        ],
    }
