from pathlib import Path

import pytest

from pyrepnix.config.organization import apply_policy, policy_report, render_policy
from pyrepnix.config.settings import Config, ConfigError
from pyrepnix.repository.detect import detect_repository


def _policy(path: Path, rules: str) -> Path:
    path.write_text('[policy]\nname = "engineering"\nversion = "1"\n' + rules)
    return path


def test_monotonic_policy_and_provenance(tmp_path: Path) -> None:
    path = _policy(
        tmp_path / "policy.toml",
        """
required-categories = ["lint", "types"]
severity-threshold = "warning"
min-lines = 80
max-complexity = 12
""",
    )
    config = Config(
        severity_threshold="info",
        coverage_min=90,
        max_complexity=8,
        category_modes={"lint": "off"},
        scope_modes={"service": {"types": "off"}},
    )
    applied = apply_policy(config, path)
    assert config.coverage_min == 90
    assert config.max_complexity == 8
    assert config.severity_threshold == "info"
    assert config.mode("lint") == config.mode("types", "service") == "required"
    assert len(applied["sha256"]) == 64
    assert applied["drift"]
    assert not applied["violations"]
    assert apply_policy(config, path)["drift"] == []


def test_execution_requires_repository_opt_in(tmp_path: Path) -> None:
    path = _policy(
        tmp_path / "policy.toml",
        """
required-categories = ["tests"]
max-wheel-size-mb = 2
min-lines = 80
""",
    )
    config = Config(category_modes={"tests": "off"})
    applied = apply_policy(config, path)
    assert config.mode("tests") == "off"
    assert config.package_build is False
    assert config.max_wheel_size_mb is None
    assert config.coverage_min is None
    assert len(applied["violations"]) == 4


def test_coverage_existing_config(tmp_path: Path) -> None:
    path = _policy(tmp_path / "policy.toml", "min-lines = 80\n")
    (tmp_path / ".coveragerc").write_text("[run]\nbranch = True\n")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\ndependencies = ["coverage"]\n')
    config = Config()
    applied = apply_policy(config, path, ctx=detect_repository(tmp_path))
    assert not applied["violations"]
    assert config.coverage_min == 80


@pytest.mark.parametrize(
    "rules",
    [
        "min-lines = true",
        "min-branches = nan",
        "max-wheel-size-mb = 0",
        "max-complexity = 3.5",
        'required-categories = ["lint", "lint"]',
        'command = ["echo", "bad"]',
    ],
)
def test_invalid_policy(tmp_path: Path, rules: str) -> None:
    path = _policy(tmp_path / "policy.toml", rules)
    with pytest.raises(ConfigError):
        apply_policy(Config(), path)


def test_read_only_fleet_report(tmp_path: Path) -> None:
    path = _policy(tmp_path / "policy.toml", 'required-categories = ["lint"]')
    repo = tmp_path / "project"
    repo.mkdir()
    source = repo / "a.py"
    source.write_text("x = 1\n")
    report = policy_report(path, [repo])
    assert not report["compliant"]
    row = report["repositories"][0]
    assert row["drift"]
    assert "lint" in row["missingRequired"]
    assert list(repo.iterdir()) == [source]
    assert not report["executed"]
    assert "Drift detected" in render_policy(report)
