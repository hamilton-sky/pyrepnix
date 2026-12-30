"""Explicit distribution of immutable, digest-pinned organization policies."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from pyrepnix.config.policy_document import parse_policy
from pyrepnix.config.settings import ConfigError

_MAX_BYTES = 1024 * 1024
_TIMEOUT_SECONDS = 10
_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_DIGEST = re.compile(r"[0-9a-fA-F]{64}")


def _identity(name: str, version: str) -> None:
    for label, value in (("name", name), ("version", version)):
        if not _SLUG.fullmatch(value) or value.endswith("."):
            raise ConfigError(f"Invalid registry policy {label}: {value!r}.")


def _digest(sha256: str) -> str:
    if not _DIGEST.fullmatch(sha256):
        raise ConfigError("Registry policy SHA256 must contain 64 hexadecimal characters.")
    return sha256.lower()


def _cache_root() -> Path:
    data = os.environ.get("XDG_DATA_HOME")
    return (
        (Path(data) if data and Path(data).is_absolute() else Path.home() / ".local" / "share")
        / "pyrepnix"
        / "policies"
    )


def _path(root: Path, name: str, version: str) -> Path:
    _identity(name, version)
    directory = root / name
    if directory.is_symlink():
        raise ConfigError("Registry policy directory must not be a symbolic link.")
    return directory / f"{version}.toml"


def _bounded(content: bytes) -> bytes:
    if len(content) > _MAX_BYTES:
        raise ConfigError("Registry policy exceeds the one MiB size limit.")
    return content


def _local_bytes(path: Path) -> bytes:
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ConfigError(f"Registry policy must be a regular file: {path}")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        flags |= getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ConfigError(f"Registry policy must be a regular file: {path}")
            return _bounded(stream.read(_MAX_BYTES + 1))
    except OSError as error:
        raise ConfigError(f"Registry policy could not be read: {error}") from error


def _validate(path: Path, name: str, version: str, sha256: str) -> dict[str, Any]:
    if path.parent.is_symlink():
        raise ConfigError("Registry policy directory must not be a symbolic link.")
    _, metadata = parse_policy(path, _local_bytes(path), identity=(name, version), digest=sha256)
    return metadata


def _install(root: Path, content: bytes, *, expected: tuple[str, str, str] | None = None) -> dict[str, Any]:
    try:
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            staged = Path(directory) / "policy.toml"
            staged.write_bytes(content)
            _, metadata = parse_policy(staged, content)
            name, version, sha256 = metadata["name"], metadata["version"], metadata["sha256"]
            destination = _path(root, name, version)
            if expected is not None and (name, version, sha256) != expected:
                raise ConfigError("Registry policy SHA256 or declared identity does not match the requested policy.")
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.parent.is_symlink():
                raise ConfigError("Registry policy directory must not be a symbolic link.")
            try:
                os.link(staged, destination)
            except FileExistsError:
                if expected is None:
                    raise ConfigError(f"Registry policy version already exists: {name}/{version}.") from None
                _validate(destination, name, version, sha256)
            return {**metadata, "path": str(destination.resolve())}
    except OSError as error:
        raise ConfigError(f"Registry policy could not be installed: {error}") from error


def publish(root: Path, policy: Path) -> dict[str, Any]:
    """Validate and atomically publish a new version to a shared registry directory."""
    return _install(root, _local_bytes(policy))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _remote_bytes(source: str, name: str, version: str) -> bytes:
    try:
        parsed = urlsplit(source)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ConfigError("Registry URL must use HTTPS without credentials, query or fragment.")
        # Ignore ambient proxy settings and reject all redirects.
        opener = build_opener(ProxyHandler({}), _NoRedirect())
        url = f"{source.rstrip('/')}/{name}/{version}.toml"
        request = Request(url, headers={"Accept": "application/toml"})  # noqa: S310
        with opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
            return _bounded(response.read(_MAX_BYTES + 1))
    except (HTTPError, URLError, HTTPException, OSError, ValueError) as error:
        raise ConfigError(f"Registry download failed: {error}") from error


def sync(source: str, name: str, version: str, sha256: str) -> Path:
    """Fetch one explicitly requested version and verify before atomic local installation."""
    _identity(name, version)
    sha256 = _digest(sha256)
    try:
        scheme = "" if re.match(r"^[A-Za-z]:", source) else urlsplit(source).scheme
    except ValueError as error:
        raise ConfigError(f"Invalid registry source: {error}") from error
    content = _remote_bytes(source, name, version) if scheme else _local_bytes(_path(Path(source), name, version))
    if hashlib.sha256(content).hexdigest() != sha256:
        raise ConfigError("Registry policy SHA256 does not match the pinned digest.")
    metadata = _install(_cache_root(), content, expected=(name, version, sha256))
    return Path(metadata["path"])


def resolve(name: str, version: str, sha256: str) -> Path:
    """Resolve and revalidate a locally installed policy without any network access."""
    path = _path(_cache_root(), name, version)
    _validate(path, name, version, _digest(sha256))
    return path


def list_installed() -> list[dict[str, Any]]:
    """Return current local policy metadata sorted by policy name and version."""
    root = _cache_root()
    policies = []
    for path in sorted(root.glob("*/*.toml")):
        name, version = path.parent.name, path.stem
        path = _path(root, name, version)
        sha256 = hashlib.sha256(_local_bytes(path)).hexdigest()
        policies.append(_validate(path, name, version, sha256))
    return policies
