from __future__ import annotations

from conftest import Repo

from pyrepnix.config.settings import Config
from pyrepnix.providers.base import RunInput, detect
from pyrepnix.providers.python_quality import QUALITY_PROVIDERS
from pyrepnix.repository.detect import detect_repository


def _run(repo: Repo, tool: str, config: Config):
    provider = next(provider for provider in QUALITY_PROVIDERS if provider.id == tool)
    assert provider.run is not None
    return provider.run(RunInput(detect_repository(repo.root), config, [], 30, repo.root))


def test_quality_is_opt_in(repo: Repo) -> None:
    ctx = detect_repository(repo.root)
    for provider in QUALITY_PROVIDERS:
        assert not detect(provider, ctx, Config()).active
        assert detect(provider, ctx, Config(quality_tools=[provider.id])).active


def test_complexity_excludes_nested_function_branches(repo: Repo) -> None:
    repo.write(
        "src/demo/branches.py",
        """
        def outer(x):
            def nested(x):
                if x and x > 1:
                    return x
                return 0
            return nested(x)
    """,
    )
    outcome = _run(repo, "complexity", Config(max_complexity=2))
    assert [(f.file, f.line, f.metadata["complexity"]) for f in outcome.findings] == [("src/demo/branches.py", 2, 3)]


def test_duplicate_blocks_ignore_comments_and_imports(repo: Repo) -> None:
    repo.write(
        "src/demo/a.py",
        """
        import os
        def a():
            value = 1
            result = value + 2
            return result
    """,
    )
    repo.write(
        "src/demo/b.py",
        """
        import os
        def b():
            # comment
            value = 1
            result = value + 2
            return result
    """,
    )
    outcome = _run(repo, "duplicate-blocks", Config(min_duplicate_lines=3))
    assert len(outcome.findings) == 1
    finding = outcome.findings[0]
    assert (finding.file, finding.line, finding.metadata["otherFile"]) == ("src/demo/b.py", 4, "src/demo/a.py")


def test_relative_import_cycle_and_external_imports(repo: Repo) -> None:
    repo.write("src/demo/a.py", "from . import b\nimport requests\nraise RuntimeError()")
    repo.write("src/demo/b.py", "from demo import a\n")
    outcome = _run(repo, "import-cycles", Config())
    assert len(outcome.findings) == 1
    finding = outcome.findings[0]
    assert (finding.file, finding.line) == ("src/demo/a.py", 1)
    assert finding.metadata["cycle"] == ["demo.a", "demo.b", "demo.a"]


def test_syntax_error_is_visible(repo: Repo) -> None:
    repo.write("src/demo/broken.py", "def broken(:\n")
    for provider in QUALITY_PROVIDERS:
        outcome = _run(repo, provider.id, Config())
        assert len(outcome.findings) == 1
        assert outcome.findings[0].type == "analysis-failed"
        assert outcome.findings[0].file == "src/demo/broken.py"
        assert outcome.findings[0].line == 1


def test_long_import_chain_with_cycle(repo: Repo) -> None:
    for index in range(1_100):
        source = f"from . import m{index + 1}\n" if index < 1099 else "from . import m1098\n"
        repo.write(f"src/demo/m{index}.py", source)
    outcome = _run(repo, "import-cycles", Config())
    assert len(outcome.findings) == 1
    assert outcome.findings[0].metadata["cycle"] == ["demo.m1098", "demo.m1099", "demo.m1098"]


def test_repetitive_source_returns_incomplete(repo: Repo) -> None:
    repo.write("src/demo/repetitive.py", "value += 1\n" * 1_000)
    outcome = _run(repo, "duplicate-blocks", Config(min_duplicate_lines=2))
    assert outcome.error and "incomplete" in outcome.error


def test_complexity_changed_paths_are_normalized(repo: Repo) -> None:
    repo.write("-source.py", "def branch(x):\n    if x:\n        return 1\n")
    provider = QUALITY_PROVIDERS[0]
    assert provider.run is not None
    outcome = provider.run(
        RunInput(detect_repository(repo.root), Config(max_complexity=1), [], 30, repo.root, paths=["./-source.py"])
    )
    assert len(outcome.findings) == 1
    assert outcome.findings[0].file == "-source.py"


def test_external_symlink_is_reported(repo: Repo, tmp_path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-external.py"
    outside.write_text("print(1)")
    try:
        (repo.root / "external.py").symlink_to(outside)
        outcome = _run(repo, "complexity", Config())
        assert len(outcome.findings) == 1
        assert outcome.findings[0].type == "analysis-failed"
        assert outcome.findings[0].file == "external.py"
    finally:
        outside.unlink()
