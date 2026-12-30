from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

from pyrepnix.core.redaction import REDACTED, redact_argv, redact_data, redact_text
from pyrepnix.reporting.reporters import render_json
from pyrepnix.runners import command


def test_diagnostics_redact_credentials_without_mutating_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUILD_TOKEN", "private-environment-value")
    data = {
        "command": ["tool", "--password", "private-argument", "--timeout", "10"],
        "metadata": {"api_key": "private-key", "count": 5, "status": "secret scanning enabled"},
        "message": "https://user:private-password@example.org/pypi token=private-token private-environment-value",
        "case": "tokenization and key errors",
    }
    original = json.loads(json.dumps(data))
    report = render_json(data)
    assert "private-" not in report
    safe = json.loads(report)
    assert safe["command"][2] == REDACTED
    assert safe["metadata"] == {"api_key": REDACTED, "count": 5, "status": "secret scanning enabled"}
    assert safe["case"] == data["case"]
    assert data == original
    assert redact_data(safe) == safe
    assert redact_argv(["tool", "--token", "short", "ordinary"]) == ["tool", "--token", REDACTED, "ordinary"]
    output = redact_text("token=secret! --api-key private Bearer abcdefghij")
    assert output == redact_text(output)
    assert "abcdefghij" not in output


def test_command_retains_raw_structured_output_and_bounds_streams(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(command, "MAX_OUTPUT", 64)
    script = "import sys; print('token=secret-value'); print('a'*100000); print('b'*100000, file=sys.stderr)"
    result = command.run_command([sys.executable, "-c", script], tmp_path, 5)
    assert result.exit_code == 0
    assert "token=secret-value" in result.stdout
    assert result.truncated
    assert len(result.stdout) == len(result.stderr) == 64


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX process-group semantics")
def test_timeout_terminates_descendants_and_retains_partial_output(tmp_path: Path) -> None:
    marker = tmp_path / "child-finished"
    child = f"import time; from pathlib import Path; time.sleep(1.2); Path({str(marker)!r}).touch()"
    script = (
        f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); "
        "print('partial', flush=True); time.sleep(10)"
    )
    started = time.monotonic()
    result = command.run_command([sys.executable, "-c", script], tmp_path, 0.3)
    assert time.monotonic() - started < 2
    assert result.timed_out and result.exit_code is None
    assert result.stdout == "partial\n"
    time.sleep(1.3)
    assert not marker.exists()
