import hashlib
import io
import os
from http.client import HTTPException
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from pyrepnix.config import registry
from pyrepnix.config.settings import ConfigError

CONTENT = b'[policy]\nname = "engineering"\nversion = "1.2.0"\nrequired-categories = ["lint"]\n'
DIGEST = hashlib.sha256(CONTENT).hexdigest()


@pytest.fixture
def policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    path = tmp_path / "policy.toml"
    path.write_bytes(CONTENT)
    return path


def test_local_roundtrip(policy: Path, tmp_path: Path) -> None:
    root = tmp_path / "registry"
    published = registry.publish(root, policy)
    assert published["sha256"] == DIGEST
    assert Path(published["path"]) == root / "engineering" / "1.2.0.toml"
    with pytest.raises(ConfigError, match="already exists"):
        registry.publish(root, policy)
    installed = registry.sync(str(root), "engineering", "1.2.0", DIGEST)
    assert installed.read_bytes() == CONTENT
    assert registry.resolve("engineering", "1.2.0", DIGEST) == installed
    assert registry.sync(str(root), "engineering", "1.2.0", DIGEST) == installed
    assert registry.list_installed()[0]["sha256"] == DIGEST
    installed.write_bytes(CONTENT + b"\n")
    with pytest.raises(ConfigError, match="SHA256"):
        registry.resolve("engineering", "1.2.0", DIGEST)
    with pytest.raises(ConfigError, match="SHA256"):
        registry.sync(str(root), "engineering", "1.2.0", DIGEST)


def test_identity_and_digest_mismatch(policy: Path, tmp_path: Path) -> None:
    root = tmp_path / "registry"
    registry.publish(root, policy)
    with pytest.raises(ConfigError, match="SHA256"):
        registry.sync(str(root), "engineering", "1.2.0", "0" * 64)
    wrong = root / "engineering" / "2.toml"
    wrong.write_bytes(CONTENT)
    with pytest.raises(ConfigError, match="identity"):
        registry.sync(str(root), "engineering", "2", DIGEST)
    assert registry.list_installed() == []


@pytest.mark.parametrize("name", ["..", "../other", "a/b", "a\\b", ".", "%2e%2e"])
def test_unsafe_identity(name: str) -> None:
    with pytest.raises(ConfigError):
        registry.resolve(name, "1", DIGEST)


def test_https_sync(policy: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opener = MagicMock()
    opener.open.return_value = io.BytesIO(CONTENT)
    factory = MagicMock(return_value=opener)
    monkeypatch.setattr(registry, "build_opener", factory)
    path = registry.sync("https://example.test/policies", "engineering", "1.2.0", DIGEST)
    assert path.read_bytes() == CONTENT
    request = opener.open.call_args.args[0]
    assert request.full_url == "https://example.test/policies/engineering/1.2.0.toml"
    assert opener.open.call_args.kwargs["timeout"] > 0
    assert factory.call_args.args[1].redirect_request(None) is None


@pytest.mark.parametrize(
    "source", ["http://example.test", "https://user:secret@example.test", "https://example.test/?x=1"]
)
def test_rejected_urls(source: str, monkeypatch: pytest.MonkeyPatch) -> None:
    opener = MagicMock()
    monkeypatch.setattr(registry, "build_opener", opener)
    with pytest.raises(ConfigError, match="HTTPS"):
        registry.sync(source, "engineering", "1.2.0", DIGEST)
    opener.assert_not_called()


def test_download_size_limit(policy: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opener = MagicMock()
    opener.open.return_value = io.BytesIO(b"x" * (1024 * 1024 + 1))
    monkeypatch.setattr(registry, "build_opener", MagicMock(return_value=opener))
    with pytest.raises(ConfigError, match="size"):
        registry.sync("https://example.test", "engineering", "1.2.0", DIGEST)
    assert registry.list_installed() == []


def test_relative_xdg_uses_home_data_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", "relative")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert registry._cache_root() == tmp_path / ".local" / "share" / "pyrepnix" / "policies"


def test_symlinked_name_directory(policy: Path, tmp_path: Path) -> None:
    root = tmp_path / "registry"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "1.2.0.toml").write_bytes(CONTENT)
    try:
        (root / "engineering").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation unavailable")
    with pytest.raises(ConfigError, match="symbolic link"):
        registry.publish(root, policy)
    with pytest.raises(ConfigError, match="symbolic link"):
        registry.sync(str(root), "engineering", "1.2.0", DIGEST)
    cache = registry._cache_root()
    cache.mkdir(parents=True)
    (cache / "engineering").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ConfigError, match="symbolic link"):
        registry.resolve("engineering", "1.2.0", DIGEST)
    with pytest.raises(ConfigError, match="symbolic link"):
        registry.list_installed()


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs unavailable")
def test_fifo_rejected_without_opening(policy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "registry"
    target = root / "engineering" / "1.2.0.toml"
    target.parent.mkdir(parents=True)
    os.mkfifo(target)
    open_file = MagicMock(side_effect=AssertionError("FIFO must not be opened"))
    monkeypatch.setattr(os, "open", open_file)
    with pytest.raises(ConfigError, match="regular file"):
        registry.sync(str(root), "engineering", "1.2.0", DIGEST)
    open_file.assert_not_called()


def test_windows_drive_source_is_local(policy: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    local_bytes = MagicMock(return_value=CONTENT)
    remote_bytes = MagicMock()
    monkeypatch.setattr(registry, "_local_bytes", local_bytes)
    monkeypatch.setattr(registry, "_remote_bytes", remote_bytes)
    source = "C:/registry"
    registry.sync(source, "engineering", "1.2.0", DIGEST)
    local_bytes.assert_called_once_with(Path(source) / "engineering" / "1.2.0.toml")
    remote_bytes.assert_not_called()


def test_http_exception_during_download(policy: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opener = MagicMock()
    opener.open.side_effect = HTTPException("incomplete response")
    monkeypatch.setattr(registry, "build_opener", MagicMock(return_value=opener))
    with pytest.raises(ConfigError, match="download failed"):
        registry.sync("https://example.test", "engineering", "1.2.0", DIGEST)
    assert registry.list_installed() == []


def test_lookup_does_not_need_a_writable_temp_directory(policy, tmp_path, monkeypatch):
    root = tmp_path / "registry"
    registry.publish(root, policy)
    cached = registry.sync(str(root), "engineering", "1.2.0", DIGEST)

    def reject_write(*args, **kwargs):
        pytest.fail("policy lookup should be read-only")

    monkeypatch.setattr(registry.tempfile, "TemporaryDirectory", reject_write)
    assert registry.resolve("engineering", "1.2.0", DIGEST) == cached
    assert registry.list_installed()[0]["sha256"] == DIGEST
