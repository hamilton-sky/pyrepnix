"""Generate an opt-in GitHub Actions workflow and publish a safe step summary."""

from __future__ import annotations

import html
import os
import string
from pathlib import Path

from pyrepnix import __version__
from pyrepnix.core.redaction import redact_text
from pyrepnix.repository.detect import RepositoryContext

WORKFLOW_PATH = ".github/workflows/pyrepnix.yml"


def workflow(ctx: RepositoryContext) -> str:
    pin = f"pyrepnix=={__version__}"
    commands = {
        "uv": [
            "python -m pip install uv",
            "uv sync --locked" if ctx.has_file("uv.lock") else "uv sync",
            f"uv run --with {pin} pyrepnix check --format github",
        ],
        "poetry": [
            "python -m pip install poetry",
            "poetry install",
            f"poetry run pip install {pin}",
            "poetry run pyrepnix check --format github",
        ],
        "pdm": [
            "python -m pip install pdm",
            "pdm install",
            f"pdm run python -m pip install {pin}",
            "pdm run pyrepnix check --format github",
        ],
        "pipenv": [
            "python -m pip install pipenv",
            "pipenv sync --dev" if ctx.has_file("Pipfile.lock") else "pipenv install --dev",
            f"pipenv run python -m pip install {pin}",
            "pipenv run pyrepnix check --format github",
        ],
        "hatch": [
            "python -m pip install hatch",
            f"hatch run python -m pip install {pin}",
            "hatch run pyrepnix check --format github",
        ],
    }
    pip = [f"python -m pip install {pin}"]
    if ctx.has_file("requirements.txt"):
        pip.append("python -m pip install -r requirements.txt")
    if ctx.has_file("requirements-dev.txt"):
        pip.append("python -m pip install -r requirements-dev.txt")
    project = ctx.pyproject.get("project", {})
    if (isinstance(project, dict) and project.get("name")) or ctx.has_file("setup.py"):
        extras = project.get("optional-dependencies", {}) if isinstance(project, dict) else {}
        pip.append(
            "python -m pip install '.[dev]'"
            if isinstance(extras, dict) and "dev" in extras
            else "python -m pip install ."
        )
    groups = ctx.pyproject.get("dependency-groups", {})
    if isinstance(groups, dict) and "dev" in groups:
        pip.extend(["python -m pip install --upgrade pip", "python -m pip install --group dev"])
    pip.append("pyrepnix check --format github")
    steps = "\n".join(f"      - run: {command}" for command in commands.get(ctx.env_manager, pip))
    return (
        "name: PyRepnix\n"
        "on: [push, pull_request]\n"
        "permissions:\n  contents: read\n"
        "jobs:\n  check:\n    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "        with:\n          persist-credentials: false\n"
        "      - uses: actions/setup-python@v5\n"
        "        with:\n          python-version: '3.12'\n"
        f"{steps}\n"
    )


def append_step_summary(markdown: str) -> None:
    """Escape HTML and Markdown syntax from report content before appending it."""
    filename = os.environ.get("GITHUB_STEP_SUMMARY")
    if not filename:
        return
    # Preserve the report's layout while disabling raw HTML, image/link syntax,
    # and autolinks. Redaction also covers arbitrary provider output.
    escaped = html.escape(redact_text(markdown), quote=False)
    for char in "[]()!:@":
        escaped = escaped.replace(char, f"&#{ord(char)};")
    escaped = escaped.replace("www.", "www&#46;")
    escaped = "".join(c for c in escaped if c in "\n\t" or c in string.printable or c.isprintable())
    with Path(filename).open("a", encoding="utf-8") as handle:
        handle.write(escaped.rstrip() + "\n\n")
