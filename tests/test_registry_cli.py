import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from pyrepnix.cli import main
from pyrepnix.config import registry

CONTENT = b'[policy]\nname = "engineering"\nversion = "1"\n'
DIGEST = hashlib.sha256(CONTENT).hexdigest()
REFERENCE = f"@engineering/1#{DIGEST}"


def test_registry_cli_roundtrip(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    policy = tmp_path / "policy.toml"
    policy.write_bytes(CONTENT)
    source = tmp_path / "published"
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "demo.py").write_text("x = 1\n")
    assert main(["registry", "publish", str(policy), "--to", str(source)]) == 0
    assert json.loads(capsys.readouterr().out)["reference"] == REFERENCE
    assert main(["registry", "sync", "engineering", "1", "--from", str(source), "--sha256", DIGEST]) == 0
    assert json.loads(capsys.readouterr().out)["reference"] == REFERENCE
    assert main(["registry", "list"]) == 0
    installed = json.loads(capsys.readouterr().out)
    assert installed[0]["observedSha256"] == DIGEST
    assert set(installed[0]) == {"name", "version", "path", "observedSha256"}
    cached = Path(installed[0]["path"])
    assert cached.read_bytes() == CONTENT
    for command in (["audit"], ["check", "--plan"], ["explain", "lint"]):
        assert main([*command, "-C", str(repo), "--policy", REFERENCE, "--format", "json"]) == 0
        report = json.loads(capsys.readouterr().out)
        assert report["organizationPolicy"]["sha256"] == DIGEST
    assert main(["policy", REFERENCE, str(repo), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["policy"]["sha256"] == DIGEST
    assert main(["audit", "-C", str(repo), "--policy", str(policy), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["organizationPolicy"]["sha256"] == DIGEST

    # Select an older pinned version after installing a new version.
    next_content = CONTENT.replace(b'version = "1"', b'version = "2"')
    next_digest = hashlib.sha256(next_content).hexdigest()
    policy.write_bytes(next_content)
    assert main(["registry", "publish", str(policy), "--to", str(source)]) == 0
    capsys.readouterr()
    assert main(["registry", "sync", "engineering", "2", "--from", str(source), "--sha256", next_digest]) == 0
    capsys.readouterr()
    for pin, version in ((f"@engineering/2#{next_digest}", "2"), (REFERENCE, "1")):
        assert main(["policy", pin, str(repo), "--format", "json"]) == 0
        assert json.loads(capsys.readouterr().out)["policy"]["version"] == version

    # A different policy cannot overwrite an already installed immutable version.
    changed = CONTENT + b"\n"
    (source / "engineering" / "1.toml").write_bytes(changed)
    assert (
        main(
            [
                "registry",
                "sync",
                "engineering",
                "1",
                "--from",
                str(source),
                "--sha256",
                hashlib.sha256(changed).hexdigest(),
            ]
        )
        == 2
    )
    assert "SHA256" in capsys.readouterr().err
    assert cached.read_bytes() == CONTENT

    # Policy-aware commands never fetch policy contents.
    remote = Mock(side_effect=AssertionError("unexpected network access"))
    monkeypatch.setattr(registry, "_remote_bytes", remote)
    for reference in ("@engineering/1", "@engineering/2#" + DIGEST):
        assert main(["policy", reference, str(repo), "--format", "json"]) == 2
        assert capsys.readouterr().err
    cached.write_bytes(changed)
    assert main(["registry", "list"]) == 0
    observed = json.loads(capsys.readouterr().out)[0]
    assert observed["observedSha256"] == hashlib.sha256(changed).hexdigest()
    assert "reference" not in observed and "sha256" not in observed
    assert main(["audit", "-C", str(repo), "--policy", REFERENCE]) == 2
    assert "SHA256" in capsys.readouterr().err
    assert main(["policy", REFERENCE, str(repo)]) == 2
    assert "SHA256" in capsys.readouterr().err
    remote.assert_not_called()


def test_policy_pin_validates_bytes_after_resolution(tmp_path, monkeypatch):
    from pyrepnix.config.organization import apply_policy
    from pyrepnix.config.settings import Config, ConfigError

    cached = tmp_path / "policy.toml"
    cached.write_bytes(CONTENT + b"severity-threshold = 'info'\n")
    monkeypatch.setattr(registry, "resolve", lambda *_: cached)
    with pytest.raises(ConfigError, match="SHA256"):
        apply_policy(Config(), REFERENCE)


@pytest.mark.parametrize("filename", ["@policy.toml", "@org/policy.toml", "./@policy", "./@policy#file.toml"])
def test_at_prefixed_local_policy(tmp_path, monkeypatch, capsys, filename):
    monkeypatch.chdir(tmp_path)
    policy = Path(filename)
    policy.parent.mkdir(parents=True, exist_ok=True)
    policy.write_bytes(CONTENT)
    assert main(["audit", "--policy", filename, "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["organizationPolicy"]["sha256"] == DIGEST
    assert main(["policy", filename, ".", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["policy"]["sha256"] == DIGEST


def test_malformed_reference_does_not_fall_back_to_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for filename in ("@missing-pin", "@engineering/1", "@engineering/1.toml#invalid"):
        policy = Path(filename)
        policy.parent.mkdir(parents=True, exist_ok=True)
        policy.write_bytes(CONTENT)
        assert main(["audit", "--policy", filename, "--format", "json"]) == 2
        assert "Registry policy" in capsys.readouterr().err
