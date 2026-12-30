"""pyrepnix configuration: `[tool.pyrepnix]` in pyproject.toml, or a `pyrepnix.toml` file.

Configuration is optional and strict: unknown keys fail with a suggestion, like RepNix.
"""

from __future__ import annotations

import difflib
import math
import re
import shlex
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.models import SEVERITY_ORDER
from pyrepnix.repository.toml import TOMLDecodeError, load_toml

if TYPE_CHECKING:
    from pyrepnix.providers.base import Provider

MODES = ("required", "optional", "off")
BROWSER_CATEGORIES = ("interactions", "visual-regression", "runtime-accessibility")
TOP_KEYS = (
    "browser",
    "framework",
    "quality",
    "infrastructure",
    "strict",
    "workspace",
    "package",
    "api-compatibility",
    "performance",
    "categories",
    "severity-threshold",
    "execution",
    "baseline",
    "policies",
    "custom-checks",
    "probes",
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
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class ImportSuite:
    directory: str
    cwd: str
    paths: tuple[str, ...]


@dataclass
class Probe:
    id: str
    command: list[str]
    platforms: list[str]
    cwd: str
    timeout: int
    env: dict[str, str]


@dataclass(frozen=True)
class PerformanceBudget:
    max_mean_seconds: float | None = None
    max_p95_seconds: float | None = None
    max_regression_percent: float | None = None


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
    suites: dict[str, ImportSuite] = field(default_factory=dict)
    probes: list[Probe] = field(default_factory=list)
    plugins: tuple[Provider, ...] = ()
    api_paths: list[str] = field(default_factory=list)
    api_baseline: str = ".pyrepnix-api.json"
    performance_baseline: str | None = None
    performance_report: str | None = None
    performance_run: bool = False
    performance_benchmark_paths: list[str] = field(default_factory=list)
    performance_timeout_seconds: int | None = None
    performance_max_regression_percent: float = 10.0
    performance_budgets: dict[str, PerformanceBudget] = field(default_factory=dict)
    browser_suites: dict[str, list[str]] = field(default_factory=dict)
    browser_engine: str = "chromium"
    organization_policy: dict[str, Any] = field(default_factory=dict)
    infrastructure_tools: list[str] = field(default_factory=list)
    framework_tools: list[str] = field(default_factory=list)
    quality_tools: list[str] = field(default_factory=list)
    max_complexity: int = 10
    min_duplicate_lines: int = 8
    strict: bool = False
    workspace_enabled: bool = False
    verify_coverage: bool = False
    check_dependency_consistency: bool = True
    check_python_versions: bool = True
    package_build: bool = False
    verify_install: bool = False
    verify_imports: bool = False
    max_wheel_size_mb: float | None = None
    coverage_branches: float | None = None
    coverage_changed_lines: float | None = None
    coverage_base: str | None = None

    def suite_for(self, file: str) -> ImportSuite:
        # First match from the module directory up. No inheritance across suites.
        for parent in Path(file).parents:
            if suite := self.suites.get(parent.as_posix()):
                return suite
        return ImportSuite(".", self.import_cwd, tuple(self.import_path))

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


def _string_list(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(part, str) for part in value):
        raise ConfigError(f"{where} must be a list of strings.")
    return list(value)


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


def _directory(value: Any, where: str) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or "\0" in value
        or Path(value).anchor
        or ".." in Path(value).parts
    ):
        raise ConfigError(f"{where} needs a repository-relative directory.")
    return Path(value).as_posix()


def _import_settings(data: dict[str, Any], directory: str, where: str) -> ImportSuite:
    cwd = _directory(data.get("import-cwd", directory), f"{where}.import-cwd")
    paths = _expect(data.get("import-path", []), list, f"{where}.import-path")
    return ImportSuite(directory, cwd, tuple(_directory(p, f"{where}.import-path") for p in paths))


def _probes(data: dict[str, Any]) -> list[Probe]:
    probes: list[Probe] = []
    for i, raw in enumerate(_expect(data.get("probes", []), list, "probes")):
        where = f"probes[{i}]"
        _expect(raw, dict, where)
        _check_keys(raw, ("id", "command", "platforms", "cwd", "timeout-seconds", "env"), where)
        name = _expect(raw.get("id"), str, f"{where}.id")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) or any(p.id == name for p in probes):
            raise ConfigError(f"{where} needs a unique alphanumeric id (also allows -, _ and .).")
        command = _command(raw.get("command"), f"{where}.command")
        platforms = _expect(raw.get("platforms", ["linux", "windows", "macos"]), list, f"{where}.platforms")
        if not platforms or any(p not in ("linux", "windows", "macos") for p in platforms):
            raise ConfigError(f"{where}.platforms must list linux, windows or macos.")
        timeout = _expect(raw.get("timeout-seconds", 30), int, f"{where}.timeout-seconds")
        if timeout < 1:
            raise ConfigError(f"{where}.timeout-seconds must be positive.")
        env = _expect(raw.get("env", {}), dict, f"{where}.env")
        for key, value in env.items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or not isinstance(value, str) or "\0" in value:
                raise ConfigError(f"{where}.env needs environment names and string values.")
        cwd = _directory(raw.get("cwd", "."), f"{where}.cwd")
        probes.append(Probe(name, command, platforms, cwd, timeout, env))
    return probes


def _regressions(config: Config, data: dict[str, Any]) -> None:
    if "api-compatibility" in data:
        api = _expect(data["api-compatibility"], dict, "api-compatibility")
        _check_keys(api, ("paths", "baseline"), "api-compatibility")
        paths = _expect(api.get("paths"), list, "api-compatibility.paths")
        if not paths:
            raise ConfigError("api-compatibility.paths must include at least one file or directory.")
        config.api_paths = [_directory(path, "api-compatibility.paths") for path in paths]
        config.api_baseline = _relative_file(api.get("baseline", config.api_baseline), "api-compatibility.baseline")
        if Path(config.api_baseline).suffix.lower() != ".json":
            raise ConfigError("api-compatibility.baseline must be a JSON file ending in .json.")
    if "performance" in data:
        perf = _expect(data["performance"], dict, "performance")
        _check_keys(
            perf,
            ("baseline", "report", "max-regression-percent", "run", "benchmark-paths", "timeout-seconds", "budgets"),
            "performance",
        )
        config.performance_baseline = _relative_file(perf.get("baseline"), "performance.baseline")
        config.performance_run = _expect(perf.get("run", False), bool, "performance.run")
        if config.performance_run:
            if "report" in perf:
                raise ConfigError("performance.report cannot be set when performance.run is true.")
            paths = _expect(perf.get("benchmark-paths", []), list, "performance.benchmark-paths")
            config.performance_benchmark_paths = [_relative_file(path, "performance.benchmark-paths") for path in paths]
            if "timeout-seconds" in perf:
                timeout = _expect(perf["timeout-seconds"], int, "performance.timeout-seconds")
                if timeout < 1:
                    raise ConfigError("performance.timeout-seconds must be positive.")
                config.performance_timeout_seconds = timeout
        else:
            if "benchmark-paths" in perf or "timeout-seconds" in perf:
                raise ConfigError(
                    "performance.benchmark-paths and performance.timeout-seconds require performance.run."
                )
            config.performance_report = _relative_file(perf.get("report"), "performance.report")
            if config.performance_report == config.performance_baseline:
                raise ConfigError("performance.report and performance.baseline must be different files.")
        limit = perf.get("max-regression-percent", 10.0)
        if type(limit) not in (float, int) or limit < 0 or limit > 1e308 or not math.isfinite(limit):
            raise ConfigError("performance.max-regression-percent needs a finite nonnegative percentage.")
        config.performance_max_regression_percent = float(limit)
        budgets = _expect(perf.get("budgets", {}), dict, "performance.budgets")
        for name, raw in budgets.items():
            where = f"performance.budgets.{name}"
            if not isinstance(name, str) or not name.strip():
                raise ConfigError("performance.budgets needs nonempty benchmark names.")
            budget = _expect(raw, dict, where)
            _check_keys(budget, ("max-mean-seconds", "max-p95-seconds", "max-regression-percent"), where)
            if not budget:
                raise ConfigError(f"{where} needs at least one limit.")
            limits: dict[str, float] = {}
            for key, value in budget.items():
                if (
                    type(value) not in (float, int)
                    or value < 0
                    or value > 1e308
                    or not math.isfinite(value)
                    or (key != "max-regression-percent" and value == 0)
                ):
                    raise ConfigError(
                        f"{where}.{key} needs a finite limit, positive for timings and nonnegative for percentages."
                    )
                limits[key.replace("-", "_")] = float(value)
            config.performance_budgets[name] = PerformanceBudget(**limits)


def _relative_file(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ConfigError(f"{where} needs a repository-relative file.")
    path = Path(value)
    if path.anchor or ".." in path.parts or not path.name:
        raise ConfigError(f"{where} needs a repository-relative file.")
    return path.as_posix()


def _workspace_and_package(config: Config, data: dict[str, Any]) -> None:
    config.strict = _expect(data.get("strict", False), bool, "strict")
    workspace = _expect(data.get("workspace", {}), dict, "workspace")
    _check_keys(workspace, ("verify-coverage", "check-dependency-consistency", "check-python-versions"), "workspace")
    config.workspace_enabled = (
        "workspace" in data
        or "monorepo" in config.category_modes
        or any("monorepo" in modes for modes in config.scope_modes.values())
    )
    config.verify_coverage = _expect(workspace.get("verify-coverage", False), bool, "workspace.verify-coverage")
    config.check_dependency_consistency = _expect(
        workspace.get("check-dependency-consistency", True), bool, "workspace.check-dependency-consistency"
    )
    config.check_python_versions = _expect(
        workspace.get("check-python-versions", True), bool, "workspace.check-python-versions"
    )
    package = _expect(data.get("package", {}), dict, "package")
    _check_keys(package, ("build", "verify-install", "verify-imports", "max-wheel-size-mb"), "package")
    config.package_build = _expect(package.get("build", False), bool, "package.build")
    config.verify_imports = _expect(package.get("verify-imports", False), bool, "package.verify-imports")
    config.verify_install = _expect(
        package.get("verify-install", config.verify_imports), bool, "package.verify-install"
    )
    if config.verify_imports and not config.verify_install:
        raise ConfigError("package.verify-imports requires verify-install.")
    if "max-wheel-size-mb" in package:
        size = package["max-wheel-size-mb"]
        if type(size) not in (int, float) or not 0 < size <= 1e12:
            raise ConfigError("package.max-wheel-size-mb must be a positive finite number.")
        config.max_wheel_size_mb = float(size)
    if (config.verify_install or config.max_wheel_size_mb is not None) and not config.package_build:
        raise ConfigError("Package verification and budgets require explicit package.build = true.")


def _optional_tools(config: Config, data: dict[str, Any]) -> None:
    for section, allowed in (
        ("infrastructure", ("checkov", "trivy")),
        ("framework", ("django-check", "django-migrations", "fastapi-routes", "flask-routes")),
        ("quality", ("complexity", "duplicate-blocks", "import-cycles")),
    ):
        table = _expect(data.get(section, {}), dict, section)
        keys = ("tools", "max-complexity", "min-duplicate-lines") if section == "quality" else ("tools",)
        _check_keys(table, keys, section)
        tools = _expect(table.get("tools", []), list, f"{section}.tools")
        if any(not isinstance(name, str) or name not in allowed for name in tools) or len(set(tools)) != len(tools):
            raise ConfigError(f"{section}.tools must contain unique names from {', '.join(allowed)}.")
        setattr(config, section + "_tools", list(tools))
    quality = data.get("quality", {})
    config.max_complexity = _expect(quality.get("max-complexity", 10), int, "quality.max-complexity")
    config.min_duplicate_lines = _expect(quality.get("min-duplicate-lines", 8), int, "quality.min-duplicate-lines")
    if config.max_complexity < 1 or config.min_duplicate_lines < 2:
        raise ConfigError("quality.max-complexity must be positive and min-duplicate-lines at least 2.")


def parse_config(data: dict[str, Any], source: str | None = None) -> Config:
    _expect(data, dict, "[tool.pyrepnix]")
    _check_keys(data, TOP_KEYS, "[tool.pyrepnix]")
    config = Config(source=source)
    _regressions(config, data)
    config.category_modes = _parse_modes(data.get("categories", {}), "categories")
    for scope, table in _expect(data.get("scopes", {}), dict, "scopes").items():
        where = f"scopes.{scope}"
        _expect(table, dict, where)
        _check_keys(table, ("categories",), f"[tool.pyrepnix.{where}]")
        config.scope_modes[scope] = _parse_modes(table.get("categories", {}), f"{where}.categories")
    _workspace_and_package(config, data)
    _optional_tools(config, data)
    browser = _expect(data.get("browser", {}), dict, "browser")
    _check_keys(browser, ("engine", *BROWSER_CATEGORIES), "browser")
    engine = browser.get("engine", "chromium")
    if engine not in ("chromium", "firefox", "webkit"):
        raise ConfigError("browser.engine must be chromium, firefox or webkit.")
    config.browser_engine = engine
    for category in BROWSER_CATEGORIES:
        if category in browser:
            paths = _expect(browser[category], list, f"browser.{category}")
            targets = [_relative_file(path, f"browser.{category}") for path in paths]
            if not targets or len(set(targets)) != len(targets) or any(path.startswith("-") for path in targets):
                raise ConfigError(f"browser.{category} needs unique repository-relative test paths.")
            config.browser_suites[category] = targets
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
    config.license_allow = _string_list(licenses.get("allow", []), "policies.licenses.allow")
    config.license_deny = _string_list(licenses.get("deny", []), "policies.licenses.deny")
    coverage = _expect(policies.get("coverage", {}), dict, "policies.coverage")
    _check_keys(coverage, ("lines", "branches", "changed-lines"), "policies.coverage")
    for key, attribute in (
        ("lines", "coverage_min"),
        ("branches", "coverage_branches"),
        ("changed-lines", "coverage_changed_lines"),
    ):
        if key in coverage:
            minimum = coverage[key]
            if type(minimum) not in (int, float) or not 0 <= minimum <= 100:
                raise ConfigError(f"policies.coverage.{key} must be a number between 0 and 100.")
            setattr(config, attribute, float(minimum))
    providers = _expect(data.get("providers", {}), dict, "providers")
    _check_keys(providers, ("disable",), "providers")
    config.disabled_providers = _string_list(providers.get("disable", []), "providers.disable")
    tests = _expect(data.get("tests", {}), dict, "tests")
    _check_keys(
        tests, ("command", "timeout-seconds", "report", "min-executed", "import-cwd", "import-path", "suites"), "tests"
    )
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
    defaults = _import_settings(tests, ".", "tests")
    config.import_cwd, config.import_path = defaults.cwd, list(defaults.paths)
    for key, suite in _expect(tests.get("suites", {}), dict, "tests.suites").items():
        where = f"tests.suites.{key}"
        directory = _directory(key, where)
        if directory in config.suites:
            raise ConfigError(f"Duplicate import suite directory: {directory}")
        _expect(suite, dict, where)
        _check_keys(suite, ("import-cwd", "import-path"), where)
        config.suites[directory] = _import_settings(suite, directory, where)
    config.probes = _probes(data)
    for index, raw in enumerate(_expect(data.get("custom-checks", []), list, "custom-checks")):
        where = f"custom-checks[{index}]"
        _expect(raw, dict, where)
        _check_keys(raw, ("id", "name", "category", "command", "severity", "depends-on"), where)
        for key in ("id", "category", "command"):
            if key not in raw:
                raise ConfigError(f"{where} needs '{key}'.")
        category = _expect(raw["category"], str, f"{where}.category")
        if category not in CATEGORY_IDS:
            raise ConfigError(f"{where} has unknown category '{category}'.{suggest(category, CATEGORY_IDS)}")
        severity = raw.get("severity", "error")
        if not isinstance(severity, str) or severity not in SEVERITY_ORDER:
            raise ConfigError(f"{where}.severity must be info, warning, or error.")
        dependencies = _expect(raw.get("depends-on", []), list, f"{where}.depends-on")
        if any(not isinstance(d, str) or not d.strip() for d in dependencies) or len(set(dependencies)) != len(
            dependencies
        ):
            raise ConfigError(f"{where}.depends-on must list unique provider or custom check IDs.")
        if (
            not isinstance(raw["id"], str)
            or not raw["id"].strip()
            or any(c.id == raw["id"] for c in config.custom_checks)
        ):
            raise ConfigError(f"{where}.id must be a unique non-empty string.")
        from pyrepnix.providers.catalog import PROVIDERS_BY_ID

        if raw["id"] in PROVIDERS_BY_ID or raw["id"] in ("isolated-imports", "probes"):
            raise ConfigError(f"{where}.id '{raw['id']}' is reserved for a built-in provider.")
        config.custom_checks.append(
            CustomCheck(
                id=str(raw["id"]),
                name=str(raw.get("name", raw["id"])),
                category=category,
                command=_command(raw["command"], f"{where}.command"),
                severity=severity,
                depends_on=tuple(dependencies),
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
