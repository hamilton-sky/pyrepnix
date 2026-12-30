"""Verify the installed wheel and the separately packaged example plugin."""

import json
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from pyrepnix import __version__, api
from pyrepnix.schemas import get_schema, list_schemas
from pyrepnix.sdk import PLUGIN_API_VERSION


def verify(root: Path) -> None:
    if version("pyrepnix") != __version__ or PLUGIN_API_VERSION != 1:
        raise RuntimeError("Installed metadata or plugin API is inconsistent")
    for name in list_schemas():
        if "$schema" not in get_schema(name):
            raise RuntimeError(f"Missing schema definition for {name}")
    (root / "app.py").write_text('"""Example."""\n', encoding="utf-8")
    for name, result in (("audit", api.audit(root)), ("check-plan", api.plan(root)), ("check", api.check(root))):
        if not get_schema(name) or "example-readme" in json.dumps(result.report, allow_nan=False):
            raise RuntimeError(f"Unexpected implicit plugin or missing schema in {name}")
    (root / "README.md").write_text("# Example\n", encoding="utf-8")
    result = api.check(root, category="documentation", plugins=("example-readme",))
    if result.exit_code or not any(
        r["provider"] == "example-readme" and r["executed"] and r["status"] == "pass" for r in result.report["results"]
    ):
        raise RuntimeError(f"Installed plugin did not run successfully: {result.report}")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        verify(Path(directory))
