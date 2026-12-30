from __future__ import annotations

import io
import tarfile
import zipfile

import pytest

from pyrepnix.config.settings import Config
from pyrepnix.providers import artifacts
from pyrepnix.providers.base import RunInput, detect
from pyrepnix.repository.detect import detect_repository


def test_inspects_built_members_and_metadata(repo, tmp_path):
    repo.write("src/demo/__init__.py", "")
    repo.write("src/demo/py.typed", "")
    repo.write(
        "pyproject.toml", '[project]\nname="demo"\nrequires-python=">=3.10"\n[project.scripts]\ndemo="demo:main"\n'
    )
    wheel = tmp_path / "demo.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("demo/__init__.py", "")
        archive.writestr("demo-1.dist-info/METADATA", "Name: demo\nRequires-Python: >=3.11\n")
        archive.writestr("demo-1.dist-info/entry_points.txt", "[console_scripts]\ndemo=demo:wrong\n")
        archive.writestr("tests/test_demo.py", "")
    sdist = tmp_path / "demo.tar.gz"
    with tarfile.open(sdist, "w:gz") as archive:
        archive.addfile(tarfile.TarInfo("demo-1/src/demo/__init__.py"), io.BytesIO())
    config = Config(package_build=True, max_wheel_size_mb=0.00001)
    inp = RunInput(detect_repository(repo.root), config, [], 30, tmp_path)
    findings, installed = artifacts._inspect(inp, wheel, sdist)
    assert {finding.type for finding in findings} == {
        "requires-python",
        "entry-point",
        "missing-wheel-source",
        "missing-sdist-source",
        "development-file",
        "wheel-size",
    }
    assert "demo/__init__.py" in installed


def test_archive_traversal_is_rejected(tmp_path):
    path = tmp_path / "bad.tar.gz"
    with tarfile.open(path, "w:gz") as archive:
        archive.addfile(tarfile.TarInfo("demo/../../outside"), io.BytesIO())
    with pytest.raises(ValueError, match="Unsafe"):
        artifacts._sdist_paths(path)


def test_build_provider_is_opt_in(repo, tmp_path):
    ctx = detect_repository(repo.root)
    config = Config()
    assert not detect(artifacts.PACKAGE_ARTIFACTS, ctx, config).active
    config.package_build = True
    assert detect(artifacts.PACKAGE_ARTIFACTS, ctx, config).active


def test_duplicate_members_and_device_files_rejected(tmp_path):
    wheel = tmp_path / "bad.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("module.py", "")
        archive.writestr("./module.py", "")
    with zipfile.ZipFile(wheel) as archive, pytest.raises(ValueError, match="Duplicate"):
        artifacts._wheel_paths(archive)
    with zipfile.ZipFile(wheel, "w") as archive:
        item = zipfile.ZipInfo("device")
        item.external_attr = 0o020600 << 16
        archive.writestr(item, "")
    with zipfile.ZipFile(wheel) as archive, pytest.raises(ValueError, match="non-regular"):
        artifacts._wheel_paths(archive)
    source = tmp_path / "bad.tar.gz"
    with tarfile.open(source, "w:gz") as archive:
        for name in ["demo/module.py", "demo/./module.py"]:
            archive.addfile(tarfile.TarInfo(name), io.BytesIO())
    with pytest.raises(ValueError, match="Duplicate"):
        artifacts._sdist_paths(source)
