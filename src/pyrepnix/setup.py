"""`pyrepnix setup`: turn audit's baseline recommendations into a plan of packages and `[tool.X]` sections."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyrepnix.audit import run_audit
from pyrepnix.config.settings import Config, suggest
from pyrepnix.github_actions import WORKFLOW_PATH, workflow
from pyrepnix.providers.base import REPLACED_BY_TEST_COMMAND, Provider, detect, provider_applies
from pyrepnix.providers.catalog import PROVIDERS, PROVIDERS_BY_ID
from pyrepnix.providers.targets import source_targets
from pyrepnix.reporting.diagnostics import print_diagnostic
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.repository.toml import TOMLDecodeError, loads_toml
from pyrepnix.repository.transaction import SetupTransaction, TransactionError, snapshot
from pyrepnix.runners.command import run_command

CONFLICT_PAIRS = (
    ("black", "ruff-format"),
    ("mypy", "pyright"),
    ("flake8", "ruff"),
)
ENV_FILES = ("uv.lock", "poetry.lock", "pdm.lock", "Pipfile", "Pipfile.lock", "hatch.toml")
INSTALL_PREFIX = {
    "uv": ["uv", "add", "--dev"],
    "poetry": ["poetry", "add", "--group", "dev"],
    "pdm": ["pdm", "add", "-dG", "dev"],
    "pipenv": ["pipenv", "install", "--dev"],
    "pip": ["python", "-m", "pip", "install"],
}
APPEND_MARKER = "# Added by pyrepnix setup"
NO_CONFIG_FALLBACK = "it needs project-specific configuration; see its documentation."
NOT_APPLICABLE = "does not apply to this repository, so nothing is added."


class SetupError(Exception):
    """A request the plan cannot honour (an unknown provider id)."""


@dataclass
class PlannedSection:
    provider: str
    table: str
    text: str


@dataclass
class SetupPlan:
    root: str
    env_manager: str
    select: list[str] | None
    providers: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    install_argv: list[str] | None = None
    install_manual: str | None = None
    sections: list[PlannedSection] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    files: dict[str, str | None] = field(default_factory=dict)

    ci: str | None = None
    workflow_text: str | None = None

    @property
    def nothing_to_add(self) -> bool:
        return not self.packages and not self.sections and self.workflow_text is None

    @property
    def has_pending_steps(self) -> bool:
        return not self.nothing_to_add or any(not step.endswith(NOT_APPLICABLE) for step in self.manual)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "kind": "pyrepnix-setup-plan",
            "root": self.root,
            "envManager": self.env_manager,
            "select": self.select,
            "providers": self.providers,
            "packages": self.packages,
            "install": {"argv": self.install_argv, "manual": self.install_manual},
            "sections": [{"provider": s.provider, "table": s.table, "text": s.text} for s in self.sections],
            "manual": self.manual,
            "conflicts": self.conflicts,
            "files": self.files,
            "nothingToAdd": self.nothing_to_add,
            **({"ci": self.ci, "workflow": self.workflow_text} if self.ci else {}),
        }


def _sha256(ctx: RepositoryContext, rel: str) -> str | None:
    try:
        content = snapshot(ctx.root, rel).content
        return hashlib.sha256(content).hexdigest() if content is not None else None
    except TransactionError:
        return None


def _install(ctx: RepositoryContext, packages: list[str]) -> tuple[list[str] | None, str | None]:
    if not packages:
        return None, None
    names = " ".join(packages)
    if ctx.env_manager == "hatch":
        return None, f"add {names} to a Hatch environment's dependencies"
    if ctx.env_manager == "pip" and ctx.venv_bin is None:
        return (
            None,
            f"create a virtual environment, then run: python -m pip install {names} (and add to your dev requirements)",
        )
    return [*INSTALL_PREFIX.get(ctx.env_manager, INSTALL_PREFIX["pip"]), *packages], None


def _add_section(expected: dict[str, Any], section: PlannedSection) -> str | None:
    """Put the section's own values into `expected`; a reason when that would change an existing value."""
    node = expected
    for part in section.table.split("."):
        child = node.setdefault(part, {})
        if not isinstance(child, dict):
            return f"appending [{section.table}] would change an existing value"
        node = child
    added: Any = loads_toml(section.text)
    for part in section.table.split("."):
        added = added[part]
    for key, value in added.items():
        if key in node:
            return f"appending [{section.table}] would change existing values in pyproject.toml"
        node[key] = value
    return None


def _section_conflict(old_text: str, old: dict[str, Any], section: PlannedSection) -> str | None:
    separator = "" if not old_text or old_text.endswith("\n") else "\n"
    try:
        new = loads_toml(f"{old_text}{separator}\n{section.text}")
    except TOMLDecodeError as error:
        return f"appending [{section.table}] to pyproject.toml would not be valid TOML: {error}"
    expected = copy.deepcopy(old)
    reason = _add_section(expected, section)
    if reason:
        return reason
    if new != expected:
        return f"appending [{section.table}] would change existing values in pyproject.toml"
    return None


def _mypy_files(ctx: RepositoryContext) -> list[str]:
    """The importable code mypy should check: packages (folders with __init__.py) and top-level modules.

    Without `files`, mypy gets every top-level folder, and scratch folders full of same-named scripts
    (plans/a/test_x.py, plans/b/test_x.py) stop it with "Duplicate module named ...".
    """
    targets = source_targets(ctx)
    if targets in (["src"], ["."]):
        return targets
    files = [t for t in targets if t.endswith((".py", ".pyi")) or ctx.has_file(f"{t}/__init__.py")]
    return files or targets


def _section_body(provider_id: str, ctx: RepositoryContext) -> str:
    """Settings that make a new section do something sensible; an empty table means the tool's defaults."""
    if provider_id == "mypy":
        return f"files = {json.dumps(_mypy_files(ctx))}\n"
    return ""


def _manual_reason(provider: Provider, reasons: dict[str, str]) -> str:
    return reasons.get(provider.id, NO_CONFIG_FALLBACK)


def build_plan(ctx: RepositoryContext, config: Config, select: list[str] | None, *, ci: str | None = None) -> SetupPlan:
    report = run_audit(ctx, config)
    reasons = {r.provider: r.reason for r in report.recommendations}
    if select is None:
        ids = [r.provider for r in report.recommendations if r.priority == "baseline"]
    else:
        unknown = [i for i in select if i not in PROVIDERS_BY_ID]
        if unknown:
            valid = ", ".join(sorted(p.id for p in PROVIDERS))
            hint = suggest(unknown[0], PROVIDERS_BY_ID)
            raise SetupError(f"unknown provider id(s): {', '.join(unknown)}.{hint} Valid ids: {valid}")
        ids = list(select)
    ids = list(dict.fromkeys(ids))

    plan = SetupPlan(root=str(ctx.root), env_manager=ctx.env_manager, select=select)
    for provider_id in tuple(ids):
        provider = PROVIDERS_BY_ID[provider_id]
        prerequisite = provider.requires
        if (
            prerequisite is None
            or not provider_applies(provider, ctx, config)
            or detect(prerequisite, ctx, config).active
        ):
            continue
        disabled = prerequisite.id in config.disabled_providers or (
            config.test_command and prerequisite.id in REPLACED_BY_TEST_COMMAND
        )
        if disabled or not provider_applies(prerequisite, ctx, config):
            plan.manual.append(
                f"{provider.name}: enable the {prerequisite.id} provider in pyrepnix before running this check."
            )
        elif prerequisite.id not in ids:
            ids.append(prerequisite.id)

    planned: list[str] = []
    for provider_id in ids:
        provider = PROVIDERS_BY_ID[provider_id]
        detection = detect(provider, ctx, config)
        if detection.active:
            continue
        planned.append(provider_id)
        if not provider.applies(ctx):
            plan.manual.append(f"{provider.name}: {NOT_APPLICABLE}")
            continue
        if provider.binary_only:
            plan.manual.append(f"{provider.name}: install the `{provider.binary}` binary ({provider.docs}).")
            continue
        if provider.packages and not detection.installed and provider.packages[0] not in plan.packages:
            plan.packages.append(provider.packages[0])
        if provider.zero_config or detection.configured:
            continue
        project_specific = (
            provider.configured_check is not None or provider.id == "import-linter" or not provider.tool_sections
        )
        if project_specific:
            plan.manual.append(f"{provider.name}: {_manual_reason(provider, reasons)}")
        else:
            table = f"tool.{provider.tool_sections[0]}"
            plan.sections.append(PlannedSection(provider.id, table, f"[{table}]\n{_section_body(provider.id, ctx)}"))
    plan.providers = planned
    plan.install_argv, plan.install_manual = _install(ctx, plan.packages)

    active_cache: dict[str, bool] = {}

    def is_active(provider_id: str) -> bool:
        if provider_id not in active_cache:
            active_cache[provider_id] = detect(PROVIDERS_BY_ID[provider_id], ctx, config).active
        return active_cache[provider_id]

    for a, b in CONFLICT_PAIRS:
        if (a in planned and (b in planned or is_active(b))) or (b in planned and is_active(a)):
            plan.conflicts.append(
                {"providers": [a, b], "reason": f"{a} and {b} do the same job; choose one of them with --select."}
            )

    parse_errors = [d for d in ctx.diagnostics if d.startswith("pyproject.toml")]
    for diagnostic in parse_errors:
        plan.conflicts.append({"providers": [], "reason": diagnostic})
    if not parse_errors:
        path = ctx.root / "pyproject.toml"
        old_text = path.read_text(encoding="utf-8") if path.is_file() else ""
        for section in plan.sections:
            reason = _section_conflict(old_text, ctx.pyproject, section)
            if reason:
                plan.conflicts.append({"providers": [section.provider], "reason": reason})

    plan.files["pyproject.toml"] = _sha256(ctx, "pyproject.toml")
    for name in ENV_FILES:
        if name in ctx.files:
            plan.files[name] = _sha256(ctx, name)
    if ci is not None:
        if ci != "github":
            raise SetupError("unknown CI integration")
        plan.ci = ci
        try:
            existing = snapshot(ctx.root, WORKFLOW_PATH).content
        except TransactionError as error:
            plan.conflicts.append({"providers": [], "reason": str(error)})
        else:
            desired = workflow(ctx)
            plan.files[WORKFLOW_PATH] = hashlib.sha256(existing).hexdigest() if existing is not None else None
            if existing is None:
                plan.workflow_text = desired
            elif existing != desired.encode("utf-8"):
                plan.conflicts.append({"providers": [], "reason": f"{WORKFLOW_PATH} exists with different content"})
    return plan


def load_saved_plan(ctx: RepositoryContext, config: Config, path: Path) -> SetupPlan:
    """Read a saved plan as untrusted data and return the plan recomputed from the repository.

    Nothing from the file is executed or written: only its `select` and the recorded file hashes are used.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise SetupError(f"cannot read the saved plan {path}: {error}") from error
    if not isinstance(data, dict) or data.get("kind") != "pyrepnix-setup-plan":
        raise SetupError(f"{path} is not a pyrepnix setup plan.")
    version = data.get("schemaVersion")
    if isinstance(version, bool) or version != 1:
        raise SetupError(f"the saved plan has an unsupported schemaVersion ({version!r}); expected 1.")
    if data.get("root") != str(ctx.root):
        raise SetupError(f"the saved plan was made for another repository ({data.get('root')!r}), not {ctx.root}.")
    select = data.get("select")
    if select is not None and not (isinstance(select, list) and all(isinstance(i, str) for i in select)):
        raise SetupError("the saved plan's select must be null or a list of provider ids.")
    saved_files = data.get("files")
    ci = data.get("ci")
    if ci is not None and ci != "github":
        raise SetupError("the saved plan has an unsupported CI integration.")
    allowed = ("pyproject.toml", *ENV_FILES, *((WORKFLOW_PATH,) if ci else ()))
    if (
        not isinstance(saved_files, dict)
        or "pyproject.toml" not in saved_files
        or any(k not in allowed or not (v is None or isinstance(v, str)) for k, v in saved_files.items())
    ):
        raise SetupError("the saved plan's files entry is not a mapping of the expected file names to hashes.")
    for name in allowed:
        if _sha256(ctx, name) != saved_files.get(name):
            raise SetupError(f"{name} changed since the plan was saved; make a new plan.")
    plan = build_plan(ctx, config, select, ci=ci)
    if plan.to_dict() != data:
        raise SetupError("the repository changed since the plan was saved, or the file was edited; make a new plan.")
    return plan


def _refuse(message: str) -> int:
    print_diagnostic(f"pyrepnix: {message}", file=sys.stderr)
    return 2


def _resolve_installer(ctx: RepositoryContext, argv: list[str]) -> list[str] | None:
    if ctx.env_manager == "pip":
        if ctx.venv_bin is None:
            return None
        for name in ("python", "python.exe"):
            path = ctx.venv_bin / name
            if path.is_file() and os.access(path, os.X_OK):
                return [str(path), *argv[1:]]
        return None
    found = ctx.find_binary(argv[0])
    return [found, *argv[1:]] if found else None


def _appended_text(old_text: str, old: dict[str, Any], sections: list[PlannedSection]) -> tuple[str, str | None]:
    separator = "" if not old_text or old_text.endswith("\n") else "\n"
    gap = "\n" if old_text else ""
    addition = f"{separator}{gap}{APPEND_MARKER}\n" + "\n".join(s.text for s in sections)
    new_text = old_text + addition
    try:
        new = loads_toml(new_text)
    except TOMLDecodeError as error:
        return new_text, f"appending the planned sections would not be valid TOML: {error}"
    expected = copy.deepcopy(old)
    for section in sections:
        try:
            reason = _add_section(expected, section)
        except TOMLDecodeError as error:
            return new_text, f"appending the planned sections would not be valid TOML: {error}"
        if reason:
            return new_text, reason
    if new != expected:
        return new_text, "appending the planned sections would change existing values in pyproject.toml"
    return new_text, None


@dataclass(frozen=True)
class PreparedSetup:
    install: list[str] | None
    old_bytes: bytes | None
    new_bytes: bytes
    edits: tuple[tuple[str, bytes | None, bytes], ...] = ()


def _check_plan_files(ctx: RepositoryContext, plan: SetupPlan) -> None:
    if plan.root != str(ctx.root):
        raise SetupError("the plan belongs to another repository, nothing was changed.")
    for name in ("pyproject.toml", *ENV_FILES, *((WORKFLOW_PATH,) if plan.ci else ())):
        try:
            content = snapshot(ctx.root, name).content
            actual = hashlib.sha256(content).hexdigest() if content is not None else None
        except TransactionError as error:
            raise SetupError(f"{error}, nothing was changed.") from error
        if actual != plan.files.get(name):
            raise SetupError(f"{name} changed since the plan was built; make a new plan.")


def prepare_plan(ctx: RepositoryContext, plan: SetupPlan, *, require_installer: bool = True) -> PreparedSetup:
    """Validate the plan and prepare the exact append without changing the repository."""
    if plan.conflicts:
        reasons = "; ".join(
            (" / ".join(c["providers"]) + ": " if c["providers"] else "") + c["reason"] for c in plan.conflicts
        )
        raise SetupError(f"the plan has conflicts, nothing was changed: {reasons}")
    if plan.nothing_to_add:
        return PreparedSetup(None, None, b"")

    path = ctx.root / "pyproject.toml"
    if (plan.sections or plan.install_argv) and path.is_symlink():
        raise SetupError("pyproject.toml is a symlink; refusing to rewrite it, nothing was changed.")
    _check_plan_files(ctx, plan)
    install = None
    if plan.install_argv and require_installer:
        install = _resolve_installer(ctx, plan.install_argv)
        if install is None:
            where = (
                "the project's virtual environment" if ctx.env_manager == "pip" else "the virtual environment or PATH"
            )
            raise SetupError(f"cannot find `{plan.install_argv[0]}` in {where}, nothing was changed.")

    old_bytes: bytes | None = None
    new_bytes = b""
    if plan.sections:
        try:
            old_bytes = path.read_bytes() if path.exists() else None
            old_text = (old_bytes or b"").decode("utf-8")
            old = loads_toml(old_text)
        except (OSError, UnicodeDecodeError, TOMLDecodeError) as error:
            raise SetupError(f"cannot read pyproject.toml, nothing was changed: {error}") from error
        new_text, problem = _appended_text(old_text, old, plan.sections)
        if problem:
            raise SetupError(f"{problem}; nothing was changed.")
        new_bytes = new_text.encode("utf-8")
    edits = ((WORKFLOW_PATH, None, plan.workflow_text.encode("utf-8")),) if plan.workflow_text else ()
    return PreparedSetup(install, old_bytes, new_bytes, edits)


def _installer_failed(ctx: RepositoryContext, plan: SetupPlan, transaction: SetupTransaction, reason: str) -> int:
    messages = []
    manager_files = {
        "uv": ("uv.lock",),
        "poetry": ("poetry.lock",),
        "pdm": ("pdm.lock",),
        "pipenv": ("Pipfile", "Pipfile.lock"),
    }.get(ctx.env_manager, ())
    intact = False
    try:
        intact = snapshot(ctx.root, "pyproject.toml") == transaction.expected["pyproject.toml"]
    except TransactionError as error:
        messages.append(f"Could not safely inspect pyproject.toml ({error}).")
    if not intact:
        tables = ", ".join(f"[{s.table}]" for s in plan.sections)
        messages.append(f"Could not safely roll back installer changes; review pyproject.toml ({tables}).")
    for name in ("pyproject.toml", *ENV_FILES):
        try:
            state = snapshot(ctx.root, name)
            if state == transaction.expected[name]:
                continue
            if intact and name in manager_files:
                backup = transaction.backup(name, state, "post-installer")
                messages.append(f"Saved post-installer {name} to {backup}.")
                transaction.expected[name] = state
            else:
                backup = transaction.backup(name, transaction.original[name], "original")
                messages.append(f"Preserved {name}; saved original state to {backup}.")
        except (OSError, TransactionError) as error:
            messages.append(f"Could not safely back up {name} ({error}); leaving it untouched.")
    messages.extend(transaction.rollback())
    changed = [name for name in ("pyproject.toml", *ENV_FILES) if _sha256(ctx, name) != plan.files.get(name)]
    review = ", ".join(changed) if changed else "dependency files"
    return _refuse(
        f"`{' '.join(plan.install_argv or [])}` failed ({reason}). "
        f"{' '.join(messages)} "
        f"Review {review} and your virtual environment for partial installer changes before retrying."
    )


def apply_plan(
    ctx: RepositoryContext,
    config: Config,
    plan: SetupPlan,
    *,
    yes: bool,
    render: Callable[[SetupPlan], str],
) -> int:
    """Append the planned sections, run the installer, print the manual steps; return the exit code.

    Every check runs before the first write. 0 done, 1 declined, 2 refused or the installer failed.
    """
    try:
        prepared = prepare_plan(ctx, plan)
    except SetupError as error:
        return _refuse(str(error))
    if plan.nothing_to_add:
        print_diagnostic(render(plan) if plan.manual else "Nothing left to add.")
        return 0

    print_diagnostic(render(plan))
    if not yes:
        if not sys.stdin.isatty():
            return _refuse(
                "standard input is not a terminal; pass --yes to apply the plan, or --plan to only preview it."
            )
        try:
            answer = input("Apply this plan? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            print_diagnostic()
            return 1
        if answer.strip().lower() not in ("y", "yes"):
            return 1

    path = ctx.root / "pyproject.toml"
    try:
        _check_plan_files(ctx, plan)
    except SetupError as error:
        return _refuse(str(error))
    if (plan.sections or prepared.install) and path.is_symlink():
        return _refuse("pyproject.toml is a symlink; refusing to rewrite it, nothing was changed.")
    try:
        transaction = SetupTransaction(
            ctx.root, ("pyproject.toml", *ENV_FILES, *(name for name, _, _ in prepared.edits))
        )
    except TransactionError as error:
        return _refuse(str(error))
    try:
        for name in ("pyproject.toml", *ENV_FILES):
            content = transaction.original[name].content
            actual = hashlib.sha256(content).hexdigest() if content is not None else None
            if actual != plan.files.get(name):
                raise TransactionError(f"{name} changed since the plan was built")
        for name, old, _ in prepared.edits:
            if transaction.original[name].content != old:
                raise TransactionError(f"{name} changed since the plan was built")
        if plan.sections:
            transaction.write("pyproject.toml", prepared.old_bytes, prepared.new_bytes)
            print_diagnostic("Added to pyproject.toml: " + ", ".join(f"[{s.table}]" for s in plan.sections))
        for name, old, new in prepared.edits:
            transaction.write(name, old, new)
            print_diagnostic(f"Added {name}")
        if transaction.observe() != transaction.expected:
            raise TransactionError("tracked files changed before installation")
    except (TransactionError, KeyboardInterrupt) as error:
        return _refuse(f"{error or 'interrupted'}. {' '.join(transaction.rollback())}")
    if prepared.install is not None:
        try:
            result = run_command(prepared.install, ctx.root, float(config.timeout_seconds))
        except KeyboardInterrupt:
            print_diagnostic()
            return _installer_failed(ctx, plan, transaction, "interrupted")
        if result.spawn_error or result.timed_out or result.exit_code != 0:
            reason = result.spawn_error or ("timed out" if result.timed_out else f"exit code {result.exit_code}")
            print_diagnostic(result.output, file=sys.stderr)
            return _installer_failed(ctx, plan, transaction, reason)
        try:
            observed = transaction.observe()
            content = observed["pyproject.toml"].content
            if content is not None:
                project = loads_toml(content.decode("utf-8"))
                for section in plan.sections:
                    expected = loads_toml(section.text)
                    project_part = project
                    for key in section.table.split("."):
                        project_part = project_part[key]
                        expected = expected[key]
                    if not isinstance(project_part, dict) or any(
                        project_part.get(key) != value for key, value in expected.items()
                    ):
                        raise TransactionError(f"installer changed [{section.table}]")
            elif transaction.expected["pyproject.toml"].content is not None:
                raise TransactionError("installer removed pyproject.toml")
            for name, _, _ in prepared.edits:
                if observed[name] != transaction.expected[name]:
                    raise TransactionError(f"{name} changed during installation")
        except (TransactionError, TOMLDecodeError, UnicodeDecodeError, KeyError, TypeError, AttributeError) as error:
            return _installer_failed(ctx, plan, transaction, f"invalid post-installation state: {error}")
        print_diagnostic(f"Installed: {', '.join(plan.packages)}")
    elif plan.install_manual:
        print_diagnostic(f"Manual step: {plan.install_manual}")
    for item in plan.manual:
        print_diagnostic(f"Manual step: {item}")
    print_diagnostic("Done.")
    return 0
