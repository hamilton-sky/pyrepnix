"""Replace a repository file without exposing a partial write."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path


def write_atomic(path: Path, old_bytes: bytes | None, new_bytes: bytes) -> str | None:
    """Replace `path` through a temporary file in the same folder; None on success, else the reason."""
    try:
        handle, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    except OSError as error:
        return f"could not write {path.name}: {error}"
    temp = Path(temp_name)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(new_bytes)
            out.flush()
            os.fsync(out.fileno())
        if path.exists():
            shutil.copymode(path, temp)
        else:
            umask = os.umask(0)
            os.umask(umask)
            temp.chmod(0o666 & ~umask)
        if (path.read_bytes() if path.exists() else None) != old_bytes:
            return f"{path.name} changed during the operation. Nothing was written."
        os.replace(temp, path)
    except OSError as error:
        return f"could not write {path.name}: {error}"
    finally:
        temp.unlink(missing_ok=True)
    return None
