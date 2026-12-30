"""Run external tools with a timeout and bounded output. Never uses a shell."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from io import BufferedReader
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
    truncated: bool = False

    @property
    def output(self) -> str:
        return "\n".join(part for part in (self.stdout, self.stderr) if part)


def _capture(stream: BufferedReader, buffer: bytearray) -> None:
    """Drain the stream even after its retained prefix reaches the output limit."""
    with stream:
        while chunk := stream.read1(65536):
            remaining = MAX_OUTPUT + 1 - len(buffer)
            if remaining:
                buffer.extend(chunk[:remaining])


def _terminate_tree(process: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        # Taskkill takes a PID and works without requiring a console or administrator access.
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(  # noqa: S603 - OS tool and integer child PID
                [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        process.kill()


def run_command(
    args: list[str],
    cwd: Path,
    timeout: float,
    env: dict[str, str] | None = None,
    *,
    unset_env_prefixes: tuple[str, ...] = (),
) -> CommandResult:
    if not args or not args[0] or not 0 < timeout <= threading.TIMEOUT_MAX:
        return CommandResult(args, "", "", None, 0, spawn_error="Invalid command or timeout.")
    started = time.monotonic()
    merged_env = {**os.environ, "NO_COLOR": "1", "PYTHONIOENCODING": "utf-8", **(env or {})}
    merged_env = {key: value for key, value in merged_env.items() if not key.upper().startswith(unset_env_prefixes)}
    merged_env.pop("FORCE_COLOR", None)
    try:
        process = subprocess.Popen(  # noqa: S603 - args come from the provider catalog, no shell
            args,
            cwd=cwd,
            env=merged_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    except (OSError, ValueError) as error:
        return CommandResult(args, "", "", None, int((time.monotonic() - started) * 1000), spawn_error=str(error))
    assert process.stdout is not None and process.stderr is not None
    stdout, stderr = bytearray(), bytearray()
    readers = [
        threading.Thread(target=_capture, args=(process.stdout, stdout), daemon=True),
        threading.Thread(target=_capture, args=(process.stderr, stderr), daemon=True),
    ]
    for reader in readers:
        reader.start()
    deadline = started + timeout
    timed_out = False
    try:
        process.wait(timeout=max(0, deadline - time.monotonic()))
        for reader in readers:
            reader.join(timeout=max(0, deadline - time.monotonic()))
        if any(reader.is_alive() for reader in readers):
            raise subprocess.TimeoutExpired(args, timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _terminate_tree(process)
        process.wait()
        for reader in readers:
            reader.join(timeout=0.5)
    except BaseException:
        _terminate_tree(process)
        process.wait()
        raise
    return CommandResult(
        args,
        stdout[:MAX_OUTPUT].decode("utf-8", errors="replace"),
        stderr[:MAX_OUTPUT].decode("utf-8", errors="replace"),
        None if timed_out else process.returncode,
        int((time.monotonic() - started) * 1000),
        timed_out=timed_out,
        truncated=max(len(stdout), len(stderr)) > MAX_OUTPUT,
    )
