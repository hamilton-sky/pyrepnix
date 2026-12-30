"""The ordered registry of built-in Python tool providers."""

from __future__ import annotations

from pyrepnix.providers.artifacts import PACKAGE_ARTIFACTS
from pyrepnix.providers.base import Provider
from pyrepnix.providers.browser import BROWSER_PROVIDERS
from pyrepnix.providers.ci import CI_PROVIDERS
from pyrepnix.providers.custom_tests import TEST_SCRIPTS as TEST_SCRIPTS
from pyrepnix.providers.custom_tests import test_command as test_command
from pyrepnix.providers.custom_tests import test_script as test_script
from pyrepnix.providers.execution import TESTS_TIMEOUT_KEY as TESTS_TIMEOUT_KEY
from pyrepnix.providers.execution import Parser as Parser
from pyrepnix.providers.execution import _python as _python
from pyrepnix.providers.execution import simple as simple
from pyrepnix.providers.frameworks import FRAMEWORK_PROVIDERS
from pyrepnix.providers.infrastructure import INFRA_PROVIDERS
from pyrepnix.providers.monorepo import MONOREPO
from pyrepnix.providers.packaging import CHANGELOG_NAMES as CHANGELOG_NAMES
from pyrepnix.providers.packaging import CLI_PUBLISH as CLI_PUBLISH
from pyrepnix.providers.packaging import ID_TOKEN_WRITE as ID_TOKEN_WRITE
from pyrepnix.providers.packaging import PACKAGE_HEALTH_PROVIDERS, RELEASE_PROVIDERS
from pyrepnix.providers.packaging import PYPA_PUBLISH as PYPA_PUBLISH
from pyrepnix.providers.packaging import TOKEN_INPUT as TOKEN_INPUT
from pyrepnix.providers.packaging import publish_workflows as publish_workflows
from pyrepnix.providers.pytest_runner import PYTEST_ARGS as PYTEST_ARGS
from pyrepnix.providers.pytest_runner import coverage_with_tests as coverage_with_tests
from pyrepnix.providers.python_quality import QUALITY_PROVIDERS
from pyrepnix.providers.quality import (
    ARCHITECTURE_PROVIDERS,
    DEAD_CODE_PROVIDERS,
    DOCUMENTATION_PROVIDERS,
    FORMAT_PROVIDERS,
    LINT_PROVIDERS,
    TYPE_PROVIDERS,
)
from pyrepnix.providers.quality import RUFF_FORMAT_PATTERNS as RUFF_FORMAT_PATTERNS
from pyrepnix.providers.regressions import REGRESSION_PROVIDERS
from pyrepnix.providers.security import (
    CODE_SECURITY_PROVIDERS,
    LICENSE_PROVIDERS,
    SECRETS_PROVIDERS,
    SECURITY_PROVIDERS,
)
from pyrepnix.providers.testing import COVERAGE_PROVIDERS, PROPERTY_TESTING_PROVIDERS, TEST_PROVIDERS
from pyrepnix.providers.testing import hypothesis_scopes as hypothesis_scopes
from pyrepnix.providers.unittest_runner import UNITTEST_INVOCATION as UNITTEST_INVOCATION
from pyrepnix.providers.unittest_runner import unittest_suites as unittest_suites

PROVIDERS: tuple[Provider, ...] = (
    *TYPE_PROVIDERS,
    *LINT_PROVIDERS,
    *FORMAT_PROVIDERS,
    *TEST_PROVIDERS,
    *COVERAGE_PROVIDERS,
    *DEAD_CODE_PROVIDERS,
    *SECURITY_PROVIDERS,
    *CODE_SECURITY_PROVIDERS,
    *PROPERTY_TESTING_PROVIDERS,
    *ARCHITECTURE_PROVIDERS,
    *SECRETS_PROVIDERS,
    *LICENSE_PROVIDERS,
    *DOCUMENTATION_PROVIDERS,
    *RELEASE_PROVIDERS,
    *CI_PROVIDERS,
    *PACKAGE_HEALTH_PROVIDERS,
    *REGRESSION_PROVIDERS,
    MONOREPO,
    PACKAGE_ARTIFACTS,
    *BROWSER_PROVIDERS,
    *FRAMEWORK_PROVIDERS,
    *INFRA_PROVIDERS,
    *QUALITY_PROVIDERS,
)

PROVIDERS_BY_ID = {provider.id: provider for provider in PROVIDERS}
