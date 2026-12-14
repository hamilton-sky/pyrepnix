"""Run external tools with a timeout and bounded output. Never uses a shell."""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

MAX_OUTPUT = 8 * 1024 * 1024


@dataclass
class CommandResult:
    args: list[str]
    stdout: str
    stderr: str
    exit_code: int | None
    duration_ms: int
    timed_out: bool = False
    spawn_error: str | None = None

    @property
    def output(self) -> str:
        return "\n".join(part for part in (self.stdout, self.stderr) if part)


def run_command(args: list[str], cwd: Path, timeout: float, env: dict[str, str] | None = None) -> CommandResult:
    started = time.monotonic()
    merged_env = {**os.environ, "NO_COLOR": "1", "PYTHONIOENCODING": "utf-8", **(env or {})}
    merged_env.pop("FORCE_COLOR", None)
    try:
        completed = subprocess.run(  # noqa: S603 - args come from the provider catalog, no shell
            args,
            cwd=cwd,
            env=merged_env,
            capture_output=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        return CommandResult(
            args,
            _decode(error.stdout),
            _decode(error.stderr),
            None,
            int((time.monotonic() - started) * 1000),
            timed_out=True,
        )
    except OSError as error:
        return CommandResult(args, "", "", None, int((time.monotonic() - started) * 1000), spawn_error=str(error))
    return CommandResult(
        args,
        _decode(completed.stdout),
        _decode(completed.stderr),
        completed.returncode,
        int((time.monotonic() - started) * 1000),
    )


def _decode(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data[:MAX_OUTPUT]
    return data[:MAX_OUTPUT].decode("utf-8", errors="replace")
