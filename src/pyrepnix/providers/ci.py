"""GitHub Actions workflow providers."""

from __future__ import annotations

from pyrepnix.providers import normalizers as n
from pyrepnix.providers.base import Provider
from pyrepnix.providers.execution import simple
from pyrepnix.repository.detect import RepositoryContext


def _has_workflows(ctx: RepositoryContext) -> bool:
    return bool(ctx.workflow_files)


CI_PROVIDERS: tuple[Provider, ...] = (
    Provider(
        id="actionlint",
        name="actionlint",
        category="ci",
        packages=(),
        binary="actionlint",
        description="Checks GitHub Actions workflow syntax and expressions.",
        docs="https://github.com/rhysd/actionlint",
        run=simple("actionlint", lambda ctx: ["-format", "{{json .}}"], n.actionlint),
        zero_config=True,
        binary_only=True,
        priority="optional",
        applies=_has_workflows,
    ),
    Provider(
        id="zizmor",
        name="zizmor",
        category="ci",
        packages=("zizmor",),
        binary="zizmor",
        description="Finds security problems in GitHub Actions workflows.",
        docs="https://docs.zizmor.sh/",
        run=simple(
            "zizmor",
            lambda ctx: ["--format", "json", "--offline", ".github/workflows"],
            n.zizmor,
            finding_codes=tuple(range(1, 20)),
        ),
        config_files=("zizmor.yml", ".github/zizmor.yml"),
        usage=r"zizmor",
        zero_config=True,
        applies=_has_workflows,
    ),
)
