"""Stable public API for installed provider plugins."""

from pyrepnix.config.settings import Config
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.core.models import Finding, Priority, Severity, TestCounts
from pyrepnix.providers.base import Outcome, Provider, RunInput, Runner
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.runners.command import CommandResult, run_command

PLUGIN_API_VERSION = 1

__all__ = [
    "CATEGORY_IDS",
    "PLUGIN_API_VERSION",
    "CommandResult",
    "Config",
    "Finding",
    "Outcome",
    "Priority",
    "Provider",
    "RepositoryContext",
    "RunInput",
    "Runner",
    "Severity",
    "TestCounts",
    "run_command",
]
