"""Verify live benchmark collection with the installed pytest-benchmark plugin."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from pyrepnix.runners.command import run_command


def verify(root: Path) -> None:
    (root / "pyproject.toml").write_text(
        '[tool.pyrepnix.performance]\nrun = true\nbaseline = "reference.json"\n'
        '[tool.pyrepnix.performance.budgets."test_speed.py::test_sum"]\nmax-p95-seconds = 10.0\n',
        encoding="utf-8",
    )
    (root / "test_speed.py").write_text(
        "def test_sum(benchmark):\n"
        "    assert benchmark.pedantic(sum, args=(range(10),), rounds=5, iterations=2) == 45\n",
        encoding="utf-8",
    )
    reference = root / "reference.json"
    # Widely separated reference times keep this independent of runner speed.
    for mean, expected in ((10.0, 0), (1e-12, 1)):
        data = json.dumps({"benchmarks": [{"fullname": "test_speed.py::test_sum", "stats": {"mean": mean}}]})
        reference.write_text(data, encoding="utf-8")
        args = [sys.executable, "-I", "-m", "pyrepnix", "check", "performance", "--cache", "--format", "json"]
        result = run_command(args, root, 90)
        if result.exit_code != expected:
            raise RuntimeError(f"Expected exit {expected} from live benchmarks: {result.output}")
        (measurement,) = json.loads(result.stdout)["results"]
        if not measurement["executed"] or reference.read_text(encoding="utf-8") != data:
            raise RuntimeError("Expected fresh execution and an unchanged reference.")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        verify(Path(folder))
