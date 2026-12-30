"""Exercise the workspace inventory and verification workflow through the CLI."""

from __future__ import annotations

import json
import subprocess
import sys


def test_workspace_inventory_and_strict_check(repo):
    repo.write(
        "packages/core/pyproject.toml",
        '[project]\nname = "core"\n[dependency-groups]\ndev = ["ruff"]\n',
    )
    repo.write("packages/core/src/core.py", "VALUE = 1\n")
    repo.write(
        "packages/app/pyproject.toml",
        '[project]\nname = "app"\ndependencies = ["core>=1"]\n',
    )
    repo.write("packages/app/tests/test_app.py", "def test_app():\n    assert True\n")

    def run(*args):
        result = subprocess.run(
            [sys.executable, "-I", "-m", "pyrepnix", "-C", str(repo.root), *args, "--format", "json"],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode, json.loads(result.stdout)

    code, graph = run("graph")
    assert code == 0
    assert graph["edges"] == [{"source": "packages/app", "target": "packages/core", "dependency": "core"}]

    code, inventory = run("audit", "--scopes")
    assert code == 0
    assert inventory["evidenceKind"] == "configuration-inventory"
    assert not inventory["executed"] and not inventory["verified"]
    scopes = {
        scope["path"]: {category["category"]: category for category in scope["categories"]}
        for scope in inventory["scopes"]
    }
    assert scopes["packages/core"]["lint"]["coverage"] == "covered"
    assert scopes["packages/app"]["lint"]["coverage"] == "missing"

    code, explanation = run("explain", "types")
    assert code == 0
    assert all(
        scope["categories"][0]["category"] == "types" and scope["categories"][0]["coverage"] == "missing"
        for scope in explanation["scopes"]
    )

    code, check = run("check", "types", "--strict")
    assert code == 2
    assert "types@packages/core" in check["summary"]["missingRequired"]
