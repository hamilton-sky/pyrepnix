"""Provider descriptors and the shared logic to detect and run them."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from pyrepnix.config.settings import Config, ConfigError
from pyrepnix.core.models import Detection, Finding, Priority, TestCounts
from pyrepnix.repository.detect import RepositoryContext, normalize_name
from pyrepnix.runners.command import CommandResult

USAGE_FILES = (
    ".pre-commit-config.yaml",
    "Makefile",
    "tox.ini",
    "noxfile.py",
    "justfile",
    "Justfile",
    "pyproject.toml",
    "setup.cfg",
)
MAX_USAGE_BYTES = 512 * 1024
REPLACED_BY_TEST_COMMAND = frozenset({"pytest", "unittest"})
"""Test runners that step aside when `[tool.pyrepnix.tests] command` names the project's own."""


@dataclass
class RunInput:
    ctx: RepositoryContext
    config: Config
    command: list[str]
    """The resolved base command for the provider's binary (may be prefixed with `uv run` etc.)."""
    timeout: float
    tmp: Path
    scope: str | None = None
    paths: list[str] | None = None
    """Changed files for a file-level provider under `check --changed`; None runs the usual command."""
    require_property: bool = False
    force_fresh: bool = False
    """An eligible result-cache execution must bypass the tool's own incremental cache."""

    @property
    def cwd(self) -> Path:
        return self.ctx.root if self.scope in (None, ".") else self.ctx.root / self.scope


@dataclass
class Outcome:
    """What a provider run produced, before it becomes a HealthResult."""

    findings: list[Finding] = field(default_factory=list)
    error: str | None = None
    warning: str | None = None
    commands: list[CommandResult] = field(default_factory=list)
    test_counts: TestCounts | None = None
    message: str | None = None
    observed_test_call: bool = False
    observed_test_paths: set[str] = field(default_factory=set)
    observed_property_paths: set[str] = field(default_factory=set)


Runner = Callable[[RunInput], Outcome]


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    category: str
    packages: tuple[str, ...]
    binary: str | None
    description: str
    docs: str
    run: Runner | None
    """None means the provider is audit-only (its checks run inside another provider)."""
    extra_categories: tuple[str, ...] = ()
    tool_sections: tuple[str, ...] = ()
    config_files: tuple[str, ...] = ()
    ini_sections: tuple[tuple[str, str], ...] = ()
    usage: str | None = None
    """Regex that, found in pre-commit, Makefile, tox, nox, CI or pyproject, proves the tool is used."""
    zero_config: bool = False
    priority: Priority = "optional"
    applies: Callable[[RepositoryContext], bool] = lambda ctx: ctx.is_python
    configured_check: Callable[[RepositoryContext, Config], bool] | None = None
    binary_only: bool = False
    """True for tools that are not installed from PyPI (gitleaks, actionlint, ...)."""
    fixer: tuple[str, ...] = ()
    """Arguments appended to the resolved command to fix problems in place (`pyrepnix fix`)."""
    fixer_ok: tuple[int, ...] = (0,)
    """Exit codes that mean the fixer ran."""
    fix_targets: Callable[[RepositoryContext], list[str]] | None = None
    """Paths appended after `fixer`, when they depend on the repository."""
    applies_by_config: Callable[[Config], bool] | None = None
    """Makes the provider apply whatever `applies` says, when pyrepnix's configuration asks for it."""
    file_types: tuple[str, ...] | None = None
    """None: whole-program. Suffixes of the files the provider can take one by one; `("*",)` is any file."""

    requires: Provider | None = None
    """A host runner that must be active for this provider to execute."""

    depends_on: tuple[str, ...] = ()
    """Provider or custom-check IDs whose successful execution must precede this provider."""

    api_version: int | None = None
    """Declared plugin SDK version; None permits legacy providers without a declaration."""

    @property
    def categories(self) -> tuple[str, ...]:
        return (self.category, *self.extra_categories)

    @property
    def builtin(self) -> bool:
        return self.binary is None and not self.packages


def _is_plugin(provider: Provider, config: Config) -> bool:
    return any(provider is plugin for plugin in config.plugins)


def _predicate(provider: Provider, config: Config, field: str, callback: Callable[[], bool]) -> bool:
    if not _is_plugin(provider, config):
        return callback()
    try:
        result = callback()
    except (Exception, SystemExit) as error:
        raise ConfigError(f"Provider plugin {provider.id!r} failed in {field}: {error}") from error
    if type(result) is not bool:
        raise ConfigError(f"Provider plugin {provider.id!r} must return a boolean from {field}.")
    return result


def provider_applies(provider: Provider, ctx: RepositoryContext, config: Config) -> bool:
    by_config = provider.applies_by_config
    if by_config is not None and _predicate(provider, config, "applies_by_config", lambda: by_config(config)):
        return True
    return _predicate(provider, config, "applies", lambda: provider.applies(ctx))


def _tool_section(ctx: RepositoryContext, dotted: str) -> bool:
    node: object = ctx.tool
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def usage_text(ctx: RepositoryContext) -> str:
    cached = getattr(ctx, "_usage_text", None)
    if isinstance(cached, str):
        return cached
    chunks: list[str] = []
    for rel in (*USAGE_FILES, *ctx.workflow_files):
        if not ctx.has_file(rel):
            continue
        try:
            chunks.append((ctx.root / rel).read_text(encoding="utf-8", errors="replace")[:MAX_USAGE_BYTES])
        except OSError:
            continue
    # Drop comments so `"I",  # isort` in a ruff rule list does not count as running isort.
    text = re.sub(r"(^|\s)#.*$", "", "\n".join(chunks), flags=re.MULTILINE)
    ctx._usage_text = text  # type: ignore[attr-defined]
    return text


def detect(provider: Provider, ctx: RepositoryContext, config: Config) -> Detection:
    evidence: list[str] = []
    config_files: list[str] = []
    declared = [pkg for pkg in provider.packages if ctx.declares(pkg)]
    for pkg in declared:
        evidence.append(f"{pkg} declared in {', '.join(ctx.dependencies[normalize_name(pkg)][:2])}")
    used = bool(provider.usage and re.search(provider.usage, usage_text(ctx), re.MULTILINE))
    for section in provider.tool_sections:
        if _tool_section(ctx, section):
            config_files.append(f"pyproject.toml [tool.{section}]")
    for name in provider.config_files:
        if ctx.has_file(name):
            config_files.append(name)
    for file, section in provider.ini_sections:
        parser = ctx.setup_cfg if file == "setup.cfg" else ctx.tox_ini
        if parser.has_section(section):
            config_files.append(f"{file} [{section}]")
    binary_path = ctx.find_binary(provider.binary) if provider.binary else None
    in_project_env = bool(binary_path and ctx.venv_bin is not None and Path(binary_path).parent == ctx.venv_bin)
    # A PyPI tool that merely happens to be on this machine's PATH is not part of the repository's
    # tooling; count it only when the project uses or configures it. Standalone binaries (gitleaks,
    # actionlint) are never declared in Python metadata, so PATH is the only evidence for them.
    counts = bool(binary_path) and (in_project_env or provider.binary_only or used or bool(config_files))
    if counts and not declared:
        evidence.append(f"{provider.binary} found at {binary_path}")
    if _is_plugin(provider, config):
        evidence.append("loaded from an explicitly selected plugin")
    elif provider.builtin:
        evidence.append("built into pyrepnix")
    installed = bool(declared or counts or provider.builtin)

    configured = bool(config_files)
    configured_check = provider.configured_check
    if configured_check is not None and _predicate(
        provider, config, "configured_check", lambda: configured_check(ctx, config)
    ):
        configured = True
    if used:
        evidence.append("used in project automation (pre-commit, Makefile, tox, nox or CI)")
    if config_files:
        evidence.append(f"configured in {', '.join(config_files)}")
    replaced = bool(config.test_command) and provider.id in REPLACED_BY_TEST_COMMAND
    disabled = provider.id in config.disabled_providers or replaced
    applies = provider_applies(provider, ctx, config)
    active = installed and not disabled and (configured or used or provider.zero_config) and applies
    if active and provider.requires is not None and not detect(provider.requires, ctx, config).active:
        active = False
        evidence.append(f"requires an active {provider.requires.id} provider to execute {provider.name}")
    if replaced:
        evidence.append("replaced by [tool.pyrepnix.tests] command")
    elif disabled:
        evidence.append("disabled in pyrepnix configuration")
    return Detection(
        installed=installed, configured=configured or used, active=active, evidence=evidence, config_files=config_files
    )


RUNNERS = {
    "uv": ["uv", "run", "--no-sync"],
    "poetry": ["poetry", "run"],
    "pdm": ["pdm", "run"],
    "hatch": ["hatch", "run"],
    "pipenv": ["pipenv", "run"],
}


def resolve_command(provider: Provider, ctx: RepositoryContext) -> list[str] | None:
    """Find how to start the provider's tool without installing anything."""
    if provider.binary is None:
        return []
    found = ctx.find_binary(provider.binary)
    if found:
        return [found]
    if any(ctx.declares(pkg) for pkg in provider.packages):
        prefix = RUNNERS.get(ctx.env_manager)
        if prefix and ctx.find_binary(prefix[0]):
            return [*prefix, provider.binary]
    return None


def install_hint(ctx: RepositoryContext, package: str) -> str:
    return {
        "uv": f"uv add --dev {package}",
        "poetry": f"poetry add --group dev {package}",
        "pdm": f"pdm add -dG dev {package}",
        "pipenv": f"pipenv install --dev {package}",
        "hatch": f"add {package} to a Hatch environment's dependencies",
    }.get(ctx.env_manager, f"python -m pip install {package} (and add it to your dev requirements)")
