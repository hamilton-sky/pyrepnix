"""Goal and the bar: the round trip on a fixture repository, as the spec words it."""

from __future__ import annotations

from setup_fix_support import parse_plan


# **The bar:** ... on a fixture repo `pyrepnix setup --plan --format json` prints a plan, `pyrepnix setup --yes`
# applies it, and a second `--plan` reports nothing left to add (`"nothingToAdd": true`).
def test_the_bar_plan_apply_plan_again(cli, repo):
    repo.tool("uv", installs=True)
    first = parse_plan(cli(repo.root, "setup", "--plan", "--format", "json"))
    assert first["kind"] == "pyrepnix-setup-plan"
    assert first["nothingToAdd"] is False
    applied = cli(repo.root, "setup", "--yes")
    assert applied.code == 0, applied.text
    second = parse_plan(cli(repo.root, "setup", "--plan", "--format", "json"))
    assert second["nothingToAdd"] is True
