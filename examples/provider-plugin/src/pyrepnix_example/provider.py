"""Check that a repository contains a README."""

from __future__ import annotations

from pyrepnix.sdk import PLUGIN_API_VERSION, Finding, Outcome, Provider, RunInput


def check_readme(inp: RunInput) -> Outcome:
    if inp.ctx.has_file("README.md"):
        return Outcome()
    return Outcome(
        findings=[
            Finding(
                provider="example-readme",
                category="documentation",
                type="missing-readme",
                severity="warning",
                message="Add a README.md explaining the project.",
                file="README.md",
            )
        ]
    )


README_PROVIDER = Provider(
    id="example-readme",
    name="Example README check",
    category="documentation",
    packages=(),
    binary=None,
    description="Check for README.md at the repository root.",
    docs="",
    run=check_readme,
    zero_config=True,
    api_version=PLUGIN_API_VERSION,
)
