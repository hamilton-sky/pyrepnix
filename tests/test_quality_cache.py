from __future__ import annotations

import os

import pytest

from pyrepnix.check import run_check
from pyrepnix.config.settings import Config
from pyrepnix.repository.detect import detect_repository

TOOLS = {
    "complexity": "lint",
    "duplicate-blocks": "duplication",
    "import-cycles": "architecture",
}
SOURCE = "import b\ndef branch(x):\n    if x:\n        return 1\n    return 0\n"


@pytest.fixture
def quality_repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("PATH", "/nonexistent")
    (root / "a.py").write_text(SOURCE)
    (root / "b.py").write_text(SOURCE.replace("import b", "import a"))
    return root


def _run(root, tool, config=None, **kwargs):
    config = config or Config(quality_tools=[tool], max_complexity=1, min_duplicate_lines=2)
    report = run_check(detect_repository(root), config, TOOLS[tool], cache=True, provenance=False, **kwargs)
    return next(result for result in report.results if result.provider == tool)


@pytest.mark.parametrize("tool", TOOLS)
def test_quality_cache_tracks_content_and_source_membership(quality_repo, tool):
    root = quality_repo
    first = _run(root, tool)
    assert first.executed and first.findings
    cached = _run(root, tool)
    assert cached.cache_hit and not cached.executed and cached.findings == first.findings
    (root / "README.md").write_text("Unrelated change")
    assert _run(root, tool).cache_hit

    source = root / "b.py"
    info = source.stat()
    source.write_text(SOURCE)
    os.utime(source, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert not _run(root, tool).cache_hit
    assert _run(root, tool).cache_hit

    extra = root / "extra.py"
    extra.write_text(SOURCE)
    assert not _run(root, tool).cache_hit
    assert _run(root, tool).cache_hit
    extra.unlink()
    assert not _run(root, tool).cache_hit
    assert _run(root, tool).cache_hit


@pytest.mark.parametrize(
    ("tool", "setting", "limit"),
    [("complexity", "max_complexity", 10), ("duplicate-blocks", "min_duplicate_lines", 20)],
)
def test_quality_cache_tracks_thresholds(quality_repo, tool, setting, limit):
    config = Config(quality_tools=[tool], max_complexity=1, min_duplicate_lines=2)
    assert _run(quality_repo, tool, config).findings
    assert _run(quality_repo, tool, config).cache_hit
    setattr(config, setting, limit)
    result = _run(quality_repo, tool, config)
    assert not result.cache_hit and not result.findings
    assert _run(quality_repo, tool, config).cache_hit


@pytest.mark.parametrize("tool", TOOLS)
def test_quality_cache_does_not_reuse_analysis_errors(quality_repo, tool):
    (quality_repo / "broken.py").write_text("def broken(:")
    for _ in range(2):
        result = _run(quality_repo, tool)
        assert not result.cache_hit
        assert any(f.type == "analysis-failed" for f in result.findings)


@pytest.mark.parametrize("tool", TOOLS)
def test_quality_cache_bypasses_external_sources(quality_repo, tool):
    outside = quality_repo.parent / "outside.py"
    outside.write_text(SOURCE)
    (quality_repo / "link.py").symlink_to(outside)
    for _ in range(2):
        result = _run(quality_repo, tool)
        assert not result.cache_hit
        assert any(f.type == "analysis-failed" for f in result.findings)


def test_duplicate_cache_bypasses_incomplete_analysis(quality_repo):
    (quality_repo / "repeat.py").write_text("value += 1\n" * 1000)
    for _ in range(2):
        result = _run(quality_repo, "duplicate-blocks")
        assert result.status == "error" and not result.cache_hit


def test_complexity_cache_tracks_changed_targets(quality_repo):
    tool = "complexity"
    assert not _run(quality_repo, tool, changed=["a.py"]).cache_hit
    assert _run(quality_repo, tool, changed=["a.py"]).cache_hit
    result = _run(quality_repo, tool, changed=["b.py"])
    assert not result.cache_hit and {f.file for f in result.findings} == {"b.py"}
    assert _run(quality_repo, tool, changed=["b.py"]).cache_hit
