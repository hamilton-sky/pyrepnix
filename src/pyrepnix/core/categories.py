"""Health categories.

The ids match RepNix's categories so reports from both tools line up. Categories that only make
sense for JavaScript front ends (bundle size, CSS, visual regression, ...) are left out.
"""

from __future__ import annotations

CATEGORIES: dict[str, tuple[str, str]] = {
    "types": ("Type safety", "Checks whether a type checker catches mismatched values before your code runs."),
    "lint": ("Linting", "Finds suspicious or inconsistent code patterns while you are developing."),
    "format": ("Formatting", "Keeps code style consistent so reviews can focus on behavior."),
    "tests": ("Tests", "Runs automated tests that protect existing behavior from regressions."),
    "coverage": ("Test coverage", "Measures whether tests exercise enough of the code that matters."),
    "dead-code": ("Dead code", "Finds functions, imports, and dependencies that nothing in the project uses."),
    "duplication": ("Duplication", "Finds repeated code that can drift apart when one copy changes."),
    "security": ("Dependency security", "Checks declared dependencies for known security vulnerabilities."),
    "code-security": ("Source code security", "Finds security vulnerabilities in application source code."),
    "property-testing": ("Property-based testing", "Checks code properties against generated input values."),
    "architecture": (
        "Architecture boundaries",
        "Checks whether modules import only the parts of the application they are allowed to use.",
    ),
    "secrets": ("Secret scanning", "Finds credentials and other sensitive values that should not be committed."),
    "licenses": ("License policy", "Checks dependency licenses against the project's allowed and denied licenses."),
    "documentation": ("Documentation", "Checks docs and docstrings for broken or inconsistent structure."),
    "release": ("Release readiness", "Checks versioning, changelog, and release metadata before publishing."),
    "ci": ("CI workflow health", "Checks CI workflows for syntax errors and unsafe automation patterns."),
    "package-health": ("Package publishing", "Checks the package metadata that PyPI consumers receive."),
    "api-compatibility": (
        "Python API compatibility",
        "Checks whether public Python signatures remain compatible with a recorded API snapshot.",
    ),
    "performance": (
        "Performance regression",
        "Checks measured benchmark results against a reference and an allowed slowdown.",
    ),
    "interactions": ("Browser interactions", "Run project-owned Playwright interaction tests."),
    "visual-regression": ("Visual regression", "Run browser screenshot comparisons against reviewed references."),
    "runtime-accessibility": ("Runtime accessibility", "Run project-owned browser accessibility tests."),
    "framework": ("Framework checks", "Check web routes and Django deployment and migration readiness."),
    "monorepo": (
        "Monorepo health",
        "Checks workspace membership, dependencies, and health coverage across member scopes.",
    ),
}

CATEGORY_IDS: tuple[str, ...] = tuple(CATEGORIES)


def is_category(value: str) -> bool:
    return value in CATEGORIES


def category_label(category: str) -> str:
    return CATEGORIES[category][0] if category in CATEGORIES else category


def category_description(category: str) -> str:
    return CATEGORIES[category][1] if category in CATEGORIES else "This category has no additional description."
