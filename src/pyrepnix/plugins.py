"""Explicitly selected, installed provider plugins."""

from __future__ import annotations

import json
import re
from collections.abc import Collection
from importlib import metadata

from pyrepnix.config.settings import Config, ConfigError
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.models import SEVERITY_ORDER, Finding, TestCounts
from pyrepnix.providers.base import Outcome, Provider
from pyrepnix.providers.catalog import PROVIDERS, PROVIDERS_BY_ID
from pyrepnix.providers.imports import ISOLATED_IMPORTS
from pyrepnix.runners.command import CommandResult
from pyrepnix.sdk import PLUGIN_API_VERSION

PLUGIN_GROUP = "pyrepnix.providers"
_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def _strings(value: object) -> bool:
    return isinstance(value, tuple) and all(_string(part) for part in value)


def _validate(provider: object, origin: str, used_ids: set[str]) -> Provider:
    def invalid(field: str, detail: str) -> ConfigError:
        return ConfigError(f"Plugin {origin!r} has invalid {field}: {detail}.")

    if not isinstance(provider, Provider):
        raise invalid("entry point", "expected a Provider or a factory returning one")
    if provider.api_version is not None:
        if type(provider.api_version) is not int:
            raise invalid("api_version", "expected an integer")
        if provider.api_version != PLUGIN_API_VERSION:
            raise invalid(
                "api_version",
                f"unsupported plugin API version {provider.api_version}; this host supports {PLUGIN_API_VERSION}",
            )
    if not isinstance(provider.id, str) or not _ID_PATTERN.fullmatch(provider.id):
        raise invalid("id", "expected an alphanumeric id (also allows -, _ and .)")
    if provider.id in used_ids:
        raise invalid("id", f"duplicate or reserved provider id {provider.id!r}")
    if not _string(provider.name):
        raise invalid("name", "expected a non-empty string")
    for field in ("description", "docs"):
        if not isinstance(getattr(provider, field), str):
            raise invalid(field, "expected a string")
    for field in ("packages", "extra_categories", "tool_sections", "config_files", "fixer", "depends_on"):
        if not _strings(getattr(provider, field)):
            raise invalid(field, "expected a tuple of non-empty strings")
    if provider.binary is not None and not _string(provider.binary):
        raise invalid("binary", "expected a non-empty string or None")
    if not isinstance(provider.category, str) or any(c not in CATEGORY_IDS for c in provider.categories):
        raise invalid("category", f"expected known health categories ({', '.join(CATEGORY_IDS)})")
    if len(set(provider.categories)) != len(provider.categories):
        raise invalid("extra_categories", "duplicate categories")
    if not callable(provider.run):
        raise invalid("run", "expected a runner callable accepting RunInput and returning Outcome")
    if not callable(provider.applies):
        raise invalid("applies", "expected a callable")
    for field in ("configured_check", "applies_by_config", "fix_targets"):
        callback = getattr(provider, field)
        if callback is not None and not callable(callback):
            raise invalid(field, "expected a callable or None")
    for field in ("zero_config", "binary_only"):
        if type(getattr(provider, field)) is not bool:
            raise invalid(field, "expected a boolean")
    if provider.priority not in ("baseline", "optional", "advanced"):
        raise invalid("priority", "expected baseline, optional, or advanced")
    if not isinstance(provider.ini_sections, tuple) or any(
        not _strings(pair) or len(pair) != 2 or pair[0] not in ("setup.cfg", "tox.ini")
        for pair in provider.ini_sections
    ):
        raise invalid("ini_sections", "expected pairs of setup.cfg or tox.ini and section name")
    if provider.file_types is not None and not _strings(provider.file_types):
        raise invalid("file_types", "expected a tuple of suffixes or None")
    if not isinstance(provider.fixer_ok, tuple) or any(type(code) is not int for code in provider.fixer_ok):
        raise invalid("fixer_ok", "expected a tuple of integers")
    if provider.usage is not None:
        if not isinstance(provider.usage, str):
            raise invalid("usage", "expected a regex string or None")
        try:
            re.compile(provider.usage, re.MULTILINE)
        except re.error as error:
            raise invalid("usage", str(error)) from error
    if provider.requires is not None and not any(provider.requires is builtin for builtin in PROVIDERS):
        raise invalid(
            "requires", "expected a built-in host provider or None; use depends_on for execution dependencies"
        )
    if len(set(provider.depends_on)) != len(provider.depends_on):
        raise invalid("depends_on", "duplicate dependencies")
    used_ids.add(provider.id)
    return provider


def _reserved_ids(config: Config) -> set[str]:
    return {*PROVIDERS_BY_ID, ISOLATED_IMPORTS.id, "probes", *(check.id for check in config.custom_checks)}


def load_plugins(names: Collection[str], config: Config) -> tuple[Provider, ...]:
    """Load only the named installed entry points, failing on ambiguous or malformed plugins."""
    if not names:
        return ()
    try:
        entries = metadata.entry_points(group=PLUGIN_GROUP)
    except Exception as error:
        raise ConfigError(f"Could not discover installed provider plugins: {error}") from error
    selected = []
    for name in dict.fromkeys(names):
        matches = [entry for entry in entries if entry.name == name]
        if not matches:
            raise ConfigError(f"Provider plugin {name!r} is not installed (entry point group {PLUGIN_GROUP!r}).")
        if len(matches) != 1:
            raise ConfigError(f"Provider plugin {name!r} has multiple installed entry points.")
        selected.append(matches[0])
    used_ids = _reserved_ids(config)
    providers = []
    for entry in selected:
        try:
            value = entry.load()
            if not isinstance(value, Provider) and callable(value):
                value = value()
        except (Exception, SystemExit) as error:
            raise ConfigError(f"Could not load provider plugin {entry.name!r}: {error}") from error
        providers.append(_validate(value, entry.name, used_ids))
    return tuple(providers)


def providers_for(config: Config) -> tuple[Provider, ...]:
    """The ordered built-in registry and providers explicitly supplied for this invocation."""
    if config.plugins:
        used_ids = _reserved_ids(config)
        for provider in config.plugins:
            _validate(provider, getattr(provider, "id", "<unknown>"), used_ids)
    return (*PROVIDERS, *config.plugins)


def validate_outcome(provider: Provider, outcome: Outcome) -> None:
    """Validate external results before category filtering, baseline comparison or rendering."""
    if not isinstance(outcome, Outcome) or not isinstance(outcome.findings, list):
        raise ValueError("Expected an Outcome with a list of findings")
    if any(v is not None and not _string(v) for v in (outcome.message, outcome.error, outcome.warning)):
        raise ValueError("Outcome messages must be non-empty strings")
    if not isinstance(outcome.commands, list) or any(
        not isinstance(c, CommandResult)
        or not isinstance(c.args, list)
        or not c.args
        or not all(isinstance(arg, str) for arg in c.args)
        or type(c.duration_ms) is not int
        or c.duration_ms < 0
        for c in outcome.commands
    ):
        raise ValueError("Invalid provider command evidence")
    if not outcome.error and any(c.spawn_error or c.timed_out or c.exit_code is None for c in outcome.commands):
        raise ValueError("Provider command did not complete")
    counts = outcome.test_counts
    if counts is not None and (
        not isinstance(counts, TestCounts)
        or ((counts.failed or counts.errored) and not outcome.findings and not outcome.error)
    ):
        raise ValueError("Invalid or contradictory provider test counts")
    for finding in outcome.findings:
        if (
            not isinstance(finding, Finding)
            or finding.provider != provider.id
            or finding.category not in provider.categories
        ):
            raise ValueError("Finding must identify the selected provider and a declared category")
        if (
            finding.severity not in SEVERITY_ORDER
            or not all(_string(v) for v in (finding.type, finding.message, finding.fingerprint, finding.id))
            or any(
                v is not None and not isinstance(v, str)
                for v in (
                    finding.file,
                    finding.scope,
                    finding.remediation,
                    finding.documentation_url,
                    finding.rule_id,
                    finding.title,
                )
            )
            or any(v is not None and (type(v) is not int or v < 1) for v in (finding.line, finding.column))
            or not isinstance(finding.metadata, dict)
        ):
            raise ValueError("Invalid provider finding")
        json.dumps(finding.to_dict(), allow_nan=False)
