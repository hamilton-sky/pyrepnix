"""pyrepnix configuration: `[tool.pyrepnix]` in pyproject.toml, or a `pyrepnix.toml` file.

Configuration is optional and strict: unknown keys fail with a suggestion, like RepNix.
"""

from __future__ import annotations

import difflib
import shlex
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.models import SEVERITY_ORDER
from pyrepnix.repository.toml import TOMLDecodeError, load_toml

MODES = ("required", "optional", "off")
TOP_KEYS = (
    "categories",
    "severity-threshold",
    "execution",
    "baseline",
    "policies",
    "custom-checks",
    "providers",
    "scopes",
    "tests",
)
DEFAULT_TESTS_TIMEOUT = 1800


class ConfigError(Exception):
    pass


@dataclass
class CustomCheck:
    id: str
    name: str
    category: str
    command: list[str]
    severity: str = "error"


@dataclass
class Config:
    source: str | None = None
    category_modes: dict[str, str] = field(default_factory=dict)
    scope_modes: dict[str, dict[str, str]] = field(default_factory=dict)
    severity_threshold: str = "warning"
    jobs: int = 2
    timeout_seconds: int = 300
    baseline_path: str = ".pyrepnix-baseline.json"
    baseline_fail_on: str = "new"
    license_allow: list[str] = field(default_factory=list)
    license_deny: list[str] = field(default_factory=list)
    coverage_min: float | None = None
    custom_checks: list[CustomCheck] = field(default_factory=list)
    disabled_providers: list[str] = field(default_factory=list)
    test_command: list[str] | None = None
    """`[tool.pyrepnix.tests] command`: the project's own test command, run instead of pytest/unittest."""
    tests_timeout_override: int | None = None
    test_report: str | None = None
    min_executed: int = 1
    import_cwd: str = "."
    import_path: list[str] = field(default_factory=list)

    @property
    def tests_timeout_seconds(self) -> int:
        """Test suites legitimately take longer than linters: at least 30 minutes unless set."""
        if self.tests_timeout_override is not None:
            return self.tests_timeout_override
        return max(self.timeout_seconds, DEFAULT_TESTS_TIMEOUT)

    def mode(self, category: str, scope: str | None = None) -> str:
        if scope is not None and category in self.scope_modes.get(scope, {}):
            return self.scope_modes[scope][category]
        return self.category_modes.get(category, "optional")


def suggest(value: str, options: Collection[str]) -> str:
    close = difflib.get_close_matches(value, list(options), n=1)
    return f" Did you mean '{close[0]}'?" if close else ""


def _check_keys(data: dict[str, Any], allowed: tuple[str, ...], where: str) -> None:
    for key in data:
        if key not in allowed:
            raise ConfigError(f"Unknown key '{key}' in {where}.{suggest(key, allowed)}")


def _expect(value: Any, kind: type | tuple[type, ...], where: str) -> Any:
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise ConfigError(f"{where} has the wrong type.")
    return value


def _command(value: Any, where: str) -> list[str]:
    if isinstance(value, str):
        try:
            value = shlex.split(value)
        except ValueError as error:
            raise ConfigError(f"{where} could not be parsed: {error}") from error
    if not isinstance(value, list) or not all(isinstance(part, str) for part in value):
        raise ConfigError(f"{where} must be a command string or a list of strings.")
    if not value or not value[0].strip():
        raise ConfigError(f"{where} must not be empty.")
    return value


def _parse_modes(raw: Any, where: str) -> dict[str, str]:
    modes: dict[str, str] = {}
    for category, value in _expect(raw, dict, where).items():
        if category not in CATEGORY_IDS:
            raise ConfigError(f"Unknown category '{category}'.{suggest(category, CATEGORY_IDS)}")
        if isinstance(value, dict):
            _check_keys(value, ("mode",), f"{where}.{category}")
        mode = value.get("mode") if isinstance(value, dict) else value
        if mode not in MODES:
            raise ConfigError(f"Category '{category}' mode must be one of {', '.join(MODES)}.")
        modes[category] = mode
    return modes


def parse_config(data: dict[str, Any], source: str | None = None) -> Config:
    _expect(data, dict, "[tool.pyrepnix]")
    _check_keys(data, TOP_KEYS, "[tool.pyrepnix]")
    config = Config(source=source)
    config.category_modes = _parse_modes(data.get("categories", {}), "categories")
    for scope, table in _expect(data.get("scopes", {}), dict, "scopes").items():
        where = f"scopes.{scope}"
        _expect(table, dict, where)
        _check_keys(table, ("categories",), f"[tool.pyrepnix.{where}]")
        config.scope_modes[scope] = _parse_modes(table.get("categories", {}), f"{where}.categories")
    threshold = data.get("severity-threshold", "warning")
    if not isinstance(threshold, str) or threshold not in SEVERITY_ORDER:
        raise ConfigError("severity-threshold must be info, warning, or error.")
    config.severity_threshold = threshold
    execution = _expect(data.get("execution", {}), dict, "execution")
    _check_keys(execution, ("jobs", "timeout-seconds"), "execution")
    config.jobs = max(1, _expect(execution.get("jobs", 2), int, "execution.jobs"))
    config.timeout_seconds = max(1, _expect(execution.get("timeout-seconds", 300), int, "execution.timeout-seconds"))
    baseline = _expect(data.get("baseline", {}), dict, "baseline")
    _check_keys(baseline, ("path", "fail-on"), "baseline")
    config.baseline_path = _expect(baseline.get("path", config.baseline_path), str, "baseline.path")
    fail_on = baseline.get("fail-on", "new")
    if fail_on not in ("new", "all"):
        raise ConfigError("baseline.fail-on must be 'new' or 'all'.")
    config.baseline_fail_on = fail_on
    policies = _expect(data.get("policies", {}), dict, "policies")
    _check_keys(policies, ("licenses", "coverage"), "policies")
    licenses = _expect(policies.get("licenses", {}), dict, "policies.licenses")
    _check_keys(licenses, ("allow", "deny"), "policies.licenses")
    config.license_allow = list(_expect(licenses.get("allow", []), list, "policies.licenses.allow"))
    config.license_deny = list(_expect(licenses.get("deny", []), list, "policies.licenses.deny"))
    coverage = _expect(policies.get("coverage", {}), dict, "policies.coverage")
    _check_keys(coverage, ("lines",), "policies.coverage")
    if "lines" in coverage:
        minimum = coverage["lines"]
        if type(minimum) not in (int, float) or not 0 <= minimum <= 100:
            raise ConfigError("policies.coverage.lines must be a number between 0 and 100.")
        config.coverage_min = float(minimum)
    providers = _expect(data.get("providers", {}), dict, "providers")
    _check_keys(providers, ("disable",), "providers")
    config.disabled_providers = list(_expect(providers.get("disable", []), list, "providers.disable"))
    tests = _expect(data.get("tests", {}), dict, "tests")
    _check_keys(tests, ("command", "timeout-seconds", "report", "min-executed", "import-cwd", "import-path"), "tests")
    if "command" in tests:
        config.test_command = _command(tests["command"], "tests.command")
    if "timeout-seconds" in tests:
        config.tests_timeout_override = max(1, _expect(tests["timeout-seconds"], int, "tests.timeout-seconds"))
    if "report" in tests:
        report = _expect(tests["report"], str, "tests.report")
        if Path(report).suffix.lower() not in (".xml", ".json") or Path(report).anchor or ".." in Path(report).parts:
            raise ConfigError("tests.report must be a repository-relative .xml or .json file.")
        if "test-command" in config.disabled_providers:
            raise ConfigError("tests.report requires the test-command provider.")
        config.test_report = report
    if "min-executed" in tests:
        config.min_executed = _expect(tests["min-executed"], int, "tests.min-executed")
        if config.test_report is None or config.min_executed < 1:
            raise ConfigError("tests.min-executed requires tests.report and must be at least 1.")
    config.import_cwd = _expect(tests.get("import-cwd", "."), str, "tests.import-cwd")
    config.import_path = _expect(tests.get("import-path", []), list, "tests.import-path")
    for directory in [config.import_cwd, *config.import_path]:
        if not isinstance(directory, str) or not directory or Path(directory).anchor or ".." in Path(directory).parts:
            raise ConfigError("tests.import-cwd and tests.import-path need repository-relative directories.")
    for index, raw in enumerate(_expect(data.get("custom-checks", []), list, "custom-checks")):
        where = f"custom-checks[{index}]"
        _expect(raw, dict, where)
        _check_keys(raw, ("id", "name", "category", "command", "severity"), where)
        for key in ("id", "category", "command"):
            if key not in raw:
                raise ConfigError(f"{where} needs '{key}'.")
        category = _expect(raw["category"], str, f"{where}.category")
        if category not in CATEGORY_IDS:
            raise ConfigError(f"{where} has unknown category '{category}'.{suggest(category, CATEGORY_IDS)}")
        severity = raw.get("severity", "error")
        if not isinstance(severity, str) or severity not in SEVERITY_ORDER:
            raise ConfigError(f"{where}.severity must be info, warning, or error.")
        config.custom_checks.append(
            CustomCheck(
                id=str(raw["id"]),
                name=str(raw.get("name", raw["id"])),
                category=category,
                command=_command(raw["command"], f"{where}.command"),
                severity=severity,
            )
        )
    return config


def load_config(root: Path, pyproject: dict[str, Any], scopes: Collection[str] | None = None) -> Config:
    config = _load_config(root, pyproject)
    if scopes is not None:
        for path in config.scope_modes:
            if path not in scopes:
                raise ConfigError(f"Unknown scope '{path}'.{suggest(path, scopes)}")
    return config


def _load_config(root: Path, pyproject: dict[str, Any]) -> Config:
    standalone = root / "pyrepnix.toml"
    if standalone.is_file():
        try:
            return parse_config(load_toml(standalone), "pyrepnix.toml")
        except (TOMLDecodeError, UnicodeDecodeError, OSError) as error:
            raise ConfigError(f"pyrepnix.toml could not be parsed: {error}") from error
    section = pyproject.get("tool", {}).get("pyrepnix") if isinstance(pyproject.get("tool"), dict) else None
    if section is None:
        return Config()
    return parse_config(section, "pyproject.toml [tool.pyrepnix]")
