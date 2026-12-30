"""Exercise release-critical exit codes with real pytest and Hypothesis installations."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from pyrepnix.runners.command import run_command


def check(root: Path, expected: int, *args: str) -> str:
    result = run_command([sys.executable, "-I", "-m", "pyrepnix", "check", *args], root, 60)
    if result.exit_code != expected:
        raise RuntimeError(f"check {args} expected {expected}, got {result.exit_code}: {result.output}")
    return result.stdout


def verify(root: Path) -> None:
    manifest = root / "pyproject.toml"
    manifest.write_text(
        '[project]\nname = "example"\nversion = "1"\ndependencies = ["pytest", "hypothesis"]\n'
        '[tool.pyrepnix.categories]\nproperty-testing = "required"\ntests = "required"\n',
        encoding="utf-8",
    )
    suite = root / "test_property.py"
    suite.write_text(
        "from hypothesis import given, strategies as st\n"
        "@given(st.just(0))\ndef test_nonzero(value):\n    assert value != 0\n",
        encoding="utf-8",
    )
    report = json.loads(check(root, 1, "property-testing", "--format", "json"))
    if report["summary"]["testCounts"]["failed"] != 1:
        raise RuntimeError(f"Expected the failing property to be executed: {report}")
    # Isolate the test evidence gate from a missing required property provider.
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace('property-testing = "required"', ""), encoding="utf-8"
    )
    check(root, 0, "--write-baseline")
    baseline = root / ".pyrepnix-baseline.json"
    original = baseline.read_bytes()
    if not json.loads(original)["entries"]:
        raise RuntimeError("Expected a nonempty baseline")
    for code in ("# empty", "import pytest\n@pytest.mark.skip\ndef test_skipped(): pass\n"):
        suite.write_text(code, encoding="utf-8")
        report = json.loads(check(root, 2, "--format", "json"))
        if report["summary"]["resolvedFindings"] is not None or report["summary"]["testEvidence"] != "incomplete":
            raise RuntimeError(f"Incomplete evidence must not resolve findings: {report}")
        check(root, 2, "--prune-baseline")
        check(root, 2, "--write-baseline")
        if baseline.read_bytes() != original:
            raise RuntimeError("Incomplete run changed the baseline")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        verify(Path(tmp))
