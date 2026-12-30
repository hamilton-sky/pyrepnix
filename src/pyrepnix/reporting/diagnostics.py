"""Text diagnostics outside the structured report renderers."""

from __future__ import annotations

from typing import TextIO

from pyrepnix.core.redaction import redact_text


def print_diagnostic(message: str = "", *, file: TextIO | None = None) -> None:
    print(redact_text(message), file=file)
