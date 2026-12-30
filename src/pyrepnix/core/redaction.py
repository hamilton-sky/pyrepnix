"""Sanitize diagnostic output without changing provider data or executed commands."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"
_CREDENTIAL_PATTERN = (
    r"(?:password|passwd|credential|credentials|secret|token|"
    r"api[-_]?key|access[-_]?key|private[-_]?key|client[-_]?secret)"
)
_SECRET_KEY = re.compile(rf"(?:^|[-_]){_CREDENTIAL_PATTERN}$", re.IGNORECASE)
_ASSIGNMENT = re.compile(
    rf"(?P<label>\b(?:[\w-]+[-_])?{_CREDENTIAL_PATTERN}[\"']?[ \t]*[:=][ \t]*)"
    r"(?P<value>\[REDACTED\]|\"[^\"\n]*\"|'[^'\n]*'|[^\s\x1b,;\]\}\"'`]+)",
    re.IGNORECASE,
)
_URL = re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^\s/@]+:[^\s/@]+@", re.IGNORECASE)
_BEARER = re.compile(r"(\b(?:Bearer|Authorization:[ \t]*Basic)[ \t]+)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
_FLAG = re.compile(
    rf"(?P<label>--(?:[\w-]+-)?{_CREDENTIAL_PATTERN}[ \t]+)(?P<value>\"[^\"\n]*\"|'[^'\n]*'|[^\s\x1b`]+)", re.IGNORECASE
)
_TOKEN = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{15,}|AKIA[A-Z0-9]{16})\b"
)


def _secret_key(key: str) -> bool:
    return bool(_SECRET_KEY.search(key))


def _environment_secrets() -> list[str]:
    return sorted(
        {value for key, value in os.environ.items() if _secret_key(key) and len(value) >= 8}, key=len, reverse=True
    )


def redact_text(text: str) -> str:
    """Redact common credential forms and recognizably named environment secrets."""
    return _text(text, _environment_secrets())


def _text(text: str, secrets: list[str]) -> str:
    for value in secrets:
        text = text.replace(value, REDACTED)
    text = _URL.sub(r"\1[REDACTED]@", text)
    text = _BEARER.sub(r"\1[REDACTED]", text)
    text = _TOKEN.sub(REDACTED, text)
    for pattern in (_ASSIGNMENT, _FLAG):
        text = pattern.sub(
            lambda m: (
                m[0]
                if m["label"].strip().lower() == "persist-credentials:" and m["value"] == "false"
                else m["label"] + REDACTED
            ),
            text,
        )
    return text


def redact_argv(args: list[str]) -> list[str]:
    """Sanitize command arguments while preserving argument boundaries."""
    return _argv(args, _environment_secrets())


def _argv(args: list[str], secrets: list[str]) -> list[str]:
    redacted = []
    previous_secret = False
    for arg in args:
        redacted.append(REDACTED if previous_secret else _text(arg, secrets))
        previous_secret = arg.startswith("--") and "=" not in arg and _secret_key(arg[2:])
    return redacted


def redact_data(data: Any) -> Any:
    """Return a sanitized copy ready for serialization; preserve ordinary scalar values."""
    return _data(data, _environment_secrets())


def _data(data: Any, secrets: list[str]) -> Any:
    if isinstance(data, str):
        return _text(data, secrets)
    if isinstance(data, Mapping):
        return {
            _text(str(key), secrets): REDACTED if _secret_key(str(key)) else _data(value, secrets)
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        if all(isinstance(value, str) for value in data):
            return _argv(list(data), secrets)
        return [_data(value, secrets) for value in data]
    return data
