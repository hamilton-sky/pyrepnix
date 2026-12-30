"""Shared descriptions of what repository health checks can establish.

Capability declarations describe a provider's potential checks. Execution evidence is
recorded separately and must be used to establish what was actually verified.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    id: str
    category: str
    description: str


_DEFINITIONS: dict[str, dict[str, str]] = {
    "types": {"static-types": "Check annotated code for incompatible types."},
    "lint": {
        "complexity": "Identify overly complex functions.",
        "static-lint": "Check source for suspicious code patterns and lint rules.",
    },
    "format": {
        "code-format": "Check Python code formatting.",
        "import-order": "Check import ordering.",
    },
    "tests": {
        "test-execution": "Execute automated tests.",
        "isolated-imports": "Check test modules can be imported in isolation.",
    },
    "coverage": {"line-coverage": "Measure source lines exercised by tests."},
    "dead-code": {
        "unused-symbols": "Identify unused source symbols.",
        "dependency-usage": "Identify unused, missing or misplaced dependencies.",
    },
    "duplication": {"duplicate-code": "Identify repeated source code."},
    "security": {"dependency-vulnerabilities": "Check dependencies against vulnerability advisories."},
    "interactions": {"browser-interactions": "Run interactions against a browser."},
    "visual-regression": {"visual-comparison": "Exercise project screenshot tests."},
    "runtime-accessibility": {"browser-accessibility": "Exercise project accessibility tests in a browser."},
    "framework": {
        "django-deployment": "Inspect Django deployment settings.",
        "django-migrations": "Check Django migration drift.",
        "routes": "Inspect literal web route declarations.",
    },
    "code-security": {
        "infrastructure": "Audit infrastructure configuration.",
        "source-vulnerabilities": "Identify security weaknesses in source code.",
    },
    "property-testing": {"generated-inputs": "Exercise properties with generated test inputs."},
    "architecture": {
        "import-cycles": "Find circular dependencies in local imports.",
        "import-boundaries": "Check declared import boundaries.",
    },
    "secrets": {"secret-detection": "Identify exposed credentials in repository content."},
    "licenses": {"dependency-licenses": "Check dependency licenses against declared policy."},
    "documentation": {
        "spelling": "Find common spelling errors.",
        "docstring-coverage": "Measure the presence of docstrings.",
    },
    "release": {"release-metadata": "Check version, readme, license and changelog metadata."},
    "ci": {
        "workflow-validation": "Validate workflow syntax and expressions.",
        "workflow-security": "Identify unsafe workflow patterns.",
    },
    "package-health": {
        "packaging-metadata": "Validate project packaging metadata.",
        "trusted-publishing": "Check publishing workflows for trusted publishing.",
        "distribution-validation": "Validate built distribution metadata and rendering.",
    },
    "api-compatibility": {"api-signatures": "Compare public signatures against an API snapshot."},
    "performance": {"benchmark-regression": "Compare benchmark measurements against a reference."},
    "monorepo": {
        "workspace-membership": "Identify workspace member scopes.",
        "workspace-dependencies": "Identify dependencies between workspace members.",
        "scope-coverage": "Account for provider coverage across workspace member scopes.",
    },
}

CATEGORY_CAPABILITIES: dict[str, tuple[Capability, ...]] = {
    category: tuple(Capability(id, category, description) for id, description in definitions.items())
    for category, definitions in _DEFINITIONS.items()
}

_CAPABILITIES_BY_ID = {
    capability.id: capability for capabilities in CATEGORY_CAPABILITIES.values() for capability in capabilities
}

PROVIDER_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "playwright-interactions": ("browser-interactions",),
    "playwright-visual": ("visual-comparison",),
    "playwright-accessibility": ("browser-accessibility",),
    "django-check": ("django-deployment",),
    "django-migrations": ("django-migrations",),
    "fastapi-routes": ("routes",),
    "flask-routes": ("routes",),
    "trivy": ("infrastructure",),
    "checkov": ("infrastructure",),
    "complexity": ("complexity",),
    "duplicate-blocks": ("duplicate-code",),
    "import-cycles": ("import-cycles",),
    "package-artifacts": ("distribution-validation",),
    "monorepo": ("workspace-membership", "workspace-dependencies"),
    "mypy": ("static-types",),
    "pyright": ("static-types",),
    "ruff": ("static-lint",),
    "flake8": ("static-lint",),
    "pylint": ("static-lint", "duplicate-code"),
    "ruff-format": ("code-format",),
    "black": ("code-format",),
    "isort": ("import-order",),
    "pytest": ("test-execution",),
    "unittest": ("test-execution",),
    "test-command": ("test-execution",),
    "coverage": ("line-coverage",),
    "vulture": ("unused-symbols",),
    "deptry": ("dependency-usage",),
    "pip-audit": ("dependency-vulnerabilities",),
    "osv-scanner": ("dependency-vulnerabilities",),
    "bandit": ("source-vulnerabilities",),
    "semgrep": ("source-vulnerabilities",),
    "hypothesis": ("generated-inputs",),
    "import-linter": ("import-boundaries",),
    "isolated-imports": ("isolated-imports",),
    "gitleaks": ("secret-detection",),
    "pip-licenses": ("dependency-licenses",),
    "codespell": ("spelling",),
    "interrogate": ("docstring-coverage",),
    "release-metadata": ("release-metadata",),
    "actionlint": ("workflow-validation",),
    "zizmor": ("workflow-security",),
    "validate-pyproject": ("packaging-metadata",),
    "publish-workflow": ("trusted-publishing",),
    "twine": ("distribution-validation",),
    "api-compatibility": ("api-signatures",),
    "performance": ("benchmark-regression",),
}


def capabilities_for_category(category: str) -> tuple[Capability, ...]:
    return CATEGORY_CAPABILITIES.get(category, ())


def capabilities_for_provider(provider: str) -> tuple[Capability, ...]:
    return tuple(_CAPABILITIES_BY_ID[id] for id in PROVIDER_CAPABILITIES.get(provider, ()))
