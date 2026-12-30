"""Command-line interface for pyrepnix."""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from pyrepnix import __version__, ci_timing, dashboard, history
from pyrepnix.audit import run_audit
from pyrepnix.check import plan_tasks, run_check
from pyrepnix.config.baseline import BaselineError, write_baseline
from pyrepnix.config.settings import Config, ConfigError, load_config, suggest
from pyrepnix.core.categories import CATEGORIES, CATEGORY_IDS
from pyrepnix.fix import run_fix
from pyrepnix.plugins import load_plugins, providers_for
from pyrepnix.preview import preview, render_preview
from pyrepnix.reporting import reporters
from pyrepnix.reporting.diagnostics import print_diagnostic
from pyrepnix.reporting.terminal import Painter, use_color
from pyrepnix.repository.changes import ChangedFilesError, changed_files
from pyrepnix.repository.detect import detect_repository
from pyrepnix.setup import SetupError, apply_plan, build_plan, load_saved_plan

EXIT_ERROR = 2


def _category(value: str) -> str:
    if value in CATEGORY_IDS:
        return value
    hint = suggest(value, CATEGORY_IDS)
    raise argparse.ArgumentTypeError(f"unknown category '{value}'.{hint} Run `pyrepnix categories` to list them.")


def build_parser() -> argparse.ArgumentParser:
    # A subcommand's defaults must not overwrite flags supplied before the command.
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("-C", "--cwd", type=Path, metavar="PATH", help="repository root (default: current directory)")
    common.add_argument("--no-color", action="store_true", help="disable colored output")
    parser = argparse.ArgumentParser(
        prog="pyrepnix",
        parents=[common],
        description="Find and run the quality checks in a Python repository.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Getting started
  pyrepnix audit              See which checks are already in place
  pyrepnix setup --plan       Preview suggested changes without applying them
  pyrepnix check --details    Run checks and show how to address findings
  pyrepnix check lint -C app  Check just linting in the app directory

Run pyrepnix COMMAND --help for more examples.""",
    )
    parser.add_argument("--version", action="version", version=f"pyrepnix {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, title="commands", metavar="command")

    policy = sub.add_parser("policy", parents=[common], help="compare repositories with a shared local policy")
    policy.add_argument("file", help="local TOML file or @name/version#sha256 reference")
    policy.add_argument("repositories", type=Path, nargs="+", metavar="PATH")
    policy.add_argument("--format", choices=("text", "json"), default="text")
    registry = sub.add_parser("registry", parents=[common], help="publish and synchronize immutable policies")
    actions = registry.add_subparsers(dest="registry_action", required=True)
    publish = actions.add_parser("publish", help="publish a new policy version to a directory")
    publish.add_argument("file", type=Path)
    publish.add_argument("--to", type=Path, required=True, metavar="DIRECTORY")
    acquire = actions.add_parser("sync", help="install one digest-pinned policy")
    acquire.add_argument("name")
    acquire.add_argument("version")
    acquire.add_argument("--from", dest="source", required=True, help="registry directory or HTTPS URL")
    acquire.add_argument("--sha256", required=True)
    actions.add_parser("list", help="list locally synchronized policies as JSON")
    graph = sub.add_parser("graph", parents=[common], help="show local workspace dependencies")
    graph.add_argument("--format", choices=("text", "json"), default="text")
    explain = sub.add_parser("explain", parents=[common], help="explain coverage and recommendations for a category")
    explain.add_argument("category", type=_category)
    explain.add_argument("--format", choices=("text", "json"), default="text")

    snapshot = sub.add_parser("snapshot", parents=[common], help="save the configured public API for comparison")
    snapshot.add_argument("kind", choices=("api",))
    snapshot.add_argument("--overwrite", action="store_true", help="replace a previous API snapshot")

    trends = sub.add_parser("history", parents=[common], help="compare recorded full checks")
    trends.add_argument("--format", choices=("text", "json"), default="text")
    board = sub.add_parser("dashboard", parents=[common], help="browse recorded checks and inspect providers")
    board.add_argument("--once", action="store_true", help="render a static dashboard and exit")
    for view in (trends, board):
        view.add_argument("--limit", type=int, default=20, help="number of saved runs to load (1-200)")

    timing = sub.add_parser("ci-timing", parents=[common], help="analyze a completed GitHub Actions run")
    timing.add_argument("file", type=Path, nargs="?", help="saved Actions jobs API response")
    timing.add_argument("--run", type=int, help="download job timestamps via gh api")
    timing.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="OWNER/REPO for --run")
    comparison = timing.add_mutually_exclusive_group()
    comparison.add_argument("--compare", type=Path, help="previous jobs JSON file")
    comparison.add_argument("--compare-previous", action="store_true", help="find the previous similar run via gh")
    timing.add_argument("--format", choices=("text", "json"), default="text")
    timing.add_argument("--output", type=Path)

    timing.add_argument("--max-wall-seconds", type=int, metavar="N", help="exit 1 when elapsed time exceeds N seconds")

    sync = sub.add_parser("sync", parents=[common], help="review or apply setup across trusted repositories")
    sync.add_argument("roots", nargs="+", type=Path, metavar="PATH", help="repository directories relative to -C")
    sync.add_argument("--select", action="extend", nargs="+", metavar="ID", help="provider IDs (put after paths)")
    sync.add_argument("--dry-run", action="store_true", help="show plans without applying them")
    sync.add_argument("--ci", action="store_true", help="check for pending changes without writing, exit 1 on drift")
    sync.add_argument("--yes", action="store_true", help="apply all reviewed plans without prompting")

    audit = sub.add_parser("audit", parents=[common], help="see existing checks and gaps (read-only)")
    audit.add_argument("--scopes", action="store_true", help="include coverage for each workspace member")
    audit.add_argument("--details", action="store_true", help="show detection evidence and all recommendations")
    audit.add_argument("--format", choices=("text", "json", "markdown"), default="text")

    check = sub.add_parser(
        "check",
        parents=[common],
        help="run active checks and report the results",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples
  pyrepnix check tests
  pyrepnix check tests --isolated-imports tests/py
  pyrepnix check tests --probes
  pyrepnix check lint --changed --plan --history report.json
  pyrepnix check lint --changed
  pyrepnix check --changed origin/main
  pyrepnix check --format json --output report.json

Put the category before --changed. Run pyrepnix categories for the full list.
Exit codes are 0 for success, 1 for findings and 2 for an incomplete check.""",
    )
    check.add_argument("category", nargs="?", type=_category, help="run one category, such as lint or tests")
    check.add_argument("--strict", action="store_true", help="require verifiable coverage for selected scopes")
    check.add_argument("--build", action="store_true", help="build and inspect distributions for package-health")
    check.add_argument("--dashboard", action="store_true", help="browse the current full check alongside recorded runs")
    check.add_argument("--incremental", action="store_true", help="select changes since the last clean successful run")
    check.add_argument("--cache", action="store_true", help="reuse eligible unchanged local checks")
    check.add_argument("--record", action="store_true", help="save a full check summary for history and dashboard")
    check.add_argument("--plan", action="store_true", help="preview checks without executing providers")
    check.add_argument("--history", type=Path, metavar="FILE", help="estimate times from a previous JSON check report")
    diagnostic = check.add_mutually_exclusive_group()
    diagnostic.add_argument(
        "--probes",
        nargs="?",
        const="",
        metavar="ID",
        help="only run project-defined platform probes (executes project code)",
    )
    diagnostic.add_argument(
        "--isolated-imports",
        nargs="?",
        const="",
        metavar="FILE_OR_DIR",
        help="only import test modules in fresh interpreters (executes project code)",
    )
    check.add_argument("--details", action="store_true", help="show findings, locations, and remediation")
    check.add_argument(
        "--format", choices=("text", "json", "sarif", "github", "markdown", "editor", "html"), default="text"
    )
    check.add_argument("--output", type=Path, help="write the formatted report to this file")
    check.add_argument("--only-new", action="store_true", help="show only findings that are not in the baseline")
    check.add_argument(
        "--changed",
        nargs="?",
        const="",
        default=None,
        metavar="BASE",
        help="check only the files changed in git (also those changed since BASE)",
    )
    group = check.add_mutually_exclusive_group()
    group.add_argument("--write-baseline", action="store_true", help="record current findings as reviewed debt")
    group.add_argument("--prune-baseline", action="store_true", help="drop resolved findings from the baseline")
    group.add_argument("--no-baseline", action="store_true", help="ignore the baseline for this run")

    fix = sub.add_parser(
        "fix",
        parents=[common],
        help="apply automatic fixes to files and re-check",
        epilog="Example: pyrepnix fix format",
    )
    fix.add_argument("category", nargs="?", type=_category, help="fix one category, such as lint or format")
    fix.add_argument("--no-check", action="store_true", help="skip the re-check after fixing")

    setup = sub.add_parser(
        "setup",
        parents=[common],
        help="preview or install recommended tools",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples
  pyrepnix setup --plan --select ruff pytest
  pyrepnix setup --plan --format json > plan.json
  pyrepnix setup --apply-plan plan.json

Run pyrepnix categories to find provider IDs. Setup asks before changing files.""",
    )
    setup.add_argument("--plan", action="store_true", help="print the setup plan without changing anything")
    setup.add_argument("--format", choices=("text", "json"), default=None, help="plan format (only with --plan)")
    setup.add_argument(
        "--select", nargs="+", action="extend", metavar="ID", help="provider IDs separated by spaces or commas"
    )
    setup.add_argument("--apply-plan", type=Path, metavar="FILE", help="apply a plan saved with --plan --format json")
    setup.add_argument("--interactive", action="store_true", help="choose providers and review changes in a terminal")
    setup.add_argument("--ci", choices=("github",), help="include a GitHub Actions workflow")
    setup.add_argument("--yes", action="store_true", help="apply the plan without asking")

    editor = sub.add_parser("editor", help="export an editor task definition")
    editor.add_argument("target", choices=["vscode"])
    schema = sub.add_parser("schema", help="list report schemas or print one as JSON")
    schema.add_argument("name", nargs="?", help="schema name, e.g. check or audit")
    categories = sub.add_parser("categories", parents=[common], help="list category names and provider IDs")
    for command in (audit, check, explain):
        command.add_argument("--policy", help="apply a local TOML policy or @name/version#sha256 reference")
    for command in (categories, audit, check, explain):
        command.add_argument(
            "--plugin",
            action="append",
            default=[],
            metavar="NAME",
            help="load a trusted installed provider by entry point name (repeatable, executes code)",
        )
    return parser


def _emit(text: str, output: Path | None) -> None:
    if output is not None:
        output.write_text(text + "\n", encoding="utf-8")
    else:
        try:
            sys.stdout.write(text + "\n")
        except UnicodeEncodeError:
            # Escape unsupported characters even on strict legacy Windows pipes.
            # Use JSON escapes so a machine-readable report still round-trips.
            if text.startswith("pyrepnix "):
                text = text.replace("✔", "OK").replace("✘", "X").replace("—", "-").replace("→", "->")
            safe = re.sub(r"[^\x00-\x7f]", lambda m: json.dumps(m[0])[1:-1], text)
            sys.stdout.write(safe + "\n")


def _categories(config: Config) -> int:
    for cid, (label, description) in CATEGORIES.items():
        providers = ", ".join(p.id for p in providers_for(config) if cid in p.categories)
        print_diagnostic(f"{cid:<18}{label} — {description}\n{'':18}Providers: {providers}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    if not (sys.argv[1:] if argv is None else argv):
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    if args.command == "editor":
        from pyrepnix.reporting.editor import vscode_tasks

        print(json.dumps(vscode_tasks(), indent=2))
        return 0
    if args.command == "registry":
        from pyrepnix.config import registry

        try:
            if args.registry_action == "publish":
                policies = [registry.publish(args.to, args.file)]
            elif args.registry_action == "sync":
                installed = registry.sync(args.source, args.name, args.version, args.sha256)
                policies = [
                    {
                        "name": args.name,
                        "version": args.version,
                        "sha256": args.sha256.lower(),
                        "path": str(installed),
                    }
                ]
            else:
                policies = registry.list_installed()
                for policy in policies:
                    policy["observedSha256"] = policy.pop("sha256")
            if args.registry_action == "list":
                print(json.dumps(policies, indent=2))
            else:
                policy = policies[0]
                policy["reference"] = f"@{policy['name']}/{policy['version']}#{policy['sha256']}"
                print(json.dumps(policy, indent=2))
        except (ConfigError, OSError, ValueError) as error:
            print_diagnostic(f"pyrepnix: registry: {error}", file=sys.stderr)
            return EXIT_ERROR
        return 0
    if args.command == "schema":
        from pyrepnix.schemas import get_schema, list_schemas

        if args.name is None:
            print("\n".join(list_schemas()))
        else:
            try:
                definition = get_schema(args.name)
            except ValueError:
                parser.error("unknown schema. Run pyrepnix schema to list names.")
            print(json.dumps(definition, indent=2))
        return 0
    if (
        args.command == "setup"
        and args.interactive
        and (args.plan or args.apply_plan or args.select or args.yes or args.ci)
    ):
        parser.error("--interactive cannot be combined with --plan, --apply-plan, --select, --ci or --yes")
    if args.command == "sync" and args.yes and (args.dry_run or args.ci):
        parser.error("--yes cannot be combined with --dry-run or --ci")
    if args.command == "setup" and args.format is not None and not args.plan:
        parser.error("--format is only accepted with --plan")
    if args.command == "setup" and args.yes and args.plan:
        parser.error("--yes cannot be combined with --plan")
    if args.command == "setup" and args.apply_plan is not None and (args.plan or args.select is not None or args.ci):
        parser.error("--apply-plan cannot be combined with --plan, --select or --ci")
    if args.command == "check":
        if args.incremental and (
            args.changed is not None
            or args.write_baseline
            or args.prune_baseline
            or args.record
            or args.dashboard
            or args.probes is not None
            or args.isolated_imports is not None
            or args.policy
            or args.build
            or args.plugin
        ):
            parser.error("--incremental requires a regular check without additional selectors, policy or writes")
        if args.build and (
            args.category not in (None, "package-health")
            or args.probes is not None
            or args.isolated_imports is not None
        ):
            parser.error("--build requires package-health or a full check")
        if args.cache and (args.plan or args.write_baseline or args.prune_baseline):
            parser.error("--cache cannot be combined with --plan or baseline writes")
        if args.dashboard and (args.format != "text" or args.output or args.details or args.only_new):
            parser.error("--dashboard cannot be combined with other report options")
        if (args.record or args.dashboard) and (
            args.plan
            or args.write_baseline
            or args.prune_baseline
            or args.category
            or args.probes is not None
            or args.isolated_imports is not None
            or args.changed is not None
        ):
            parser.error("--record and --dashboard require a full check without baseline writes")
        if args.plan and (
            args.write_baseline or args.prune_baseline or args.only_new or args.format not in ("json", "text")
        ):
            parser.error("--plan supports text or JSON without baseline writes or --only-new")
        if args.history and not args.plan:
            parser.error("--history requires --plan")
        if (args.isolated_imports is not None or args.probes is not None) and (
            args.category not in (None, "tests")
            or args.changed is not None
            or args.write_baseline
            or args.prune_baseline
        ):
            parser.error("select isolated imports or probes with tests only, without --changed or baseline writes")
    if args.command == "check" and args.changed is not None and (args.write_baseline or args.prune_baseline):
        parser.error("--changed cannot be combined with --write-baseline or --prune-baseline")
    if args.command == "check" and args.category and (args.write_baseline or args.prune_baseline):
        parser.error("a category cannot be combined with --write-baseline or --prune-baseline")
    if args.command == "categories" and not args.plugin:
        return _categories(Config())

    root = getattr(args, "cwd", Path.cwd()).resolve()
    if not root.is_dir():
        print_diagnostic(f"pyrepnix: {root} is not a directory", file=sys.stderr)
        return EXIT_ERROR
    if args.command == "policy":
        from pyrepnix.config.organization import policy_report, render_policy
        from pyrepnix.core.redaction import redact_text

        try:
            fleet = policy_report(args.file, [(root / path).resolve() for path in args.repositories])
            _emit(reporters.render_json(fleet) if args.format == "json" else redact_text(render_policy(fleet)), None)
        except (ConfigError, OSError, ValueError) as error:
            print_diagnostic(f"pyrepnix: invalid policy or target: {error}", file=sys.stderr)
            return EXIT_ERROR
        return 0 if fleet["compliant"] else 1
    if args.command == "ci-timing":
        if args.max_wall_seconds is not None and args.max_wall_seconds <= 0:
            parser.error("--max-wall-seconds must be positive")
        if (args.run is None) == (args.file is None):
            parser.error("ci-timing needs a jobs JSON file or --run ID")
        if args.compare_previous and args.run is None:
            parser.error("--compare-previous requires --run")
        try:
            timing = (
                ci_timing.from_file(args.file)
                if args.file is not None
                else ci_timing.github_report(root, args.repo, args.run, args.compare_previous)
            )
            if args.compare:
                timing["comparison"] = ci_timing.compare(timing, ci_timing.from_file(args.compare))
            if args.max_wall_seconds is not None:
                limit = args.max_wall_seconds * 1000
                timing["budget"] = {"maxWallMs": limit, "exceeded": timing["wallMs"] > limit}
            _emit(reporters.render_json(timing) if args.format == "json" else ci_timing.render(timing), args.output)
        except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as error:
            print_diagnostic(f"pyrepnix: could not analyze CI timing: {error}", file=sys.stderr)
            return EXIT_ERROR
        return int(timing.get("budget", {}).get("exceeded", False))

    paint = Painter(use_color() and not getattr(args, "no_color", False) and getattr(args, "output", None) is None)
    if args.command in ("dashboard", "history"):
        try:
            runs = history.read(root, args.limit)
            if args.command == "dashboard":
                dashboard.display(runs, paint, once=args.once)
            else:
                _emit(
                    reporters.render_json(history.trend(runs)) if args.format == "json" else history.render(runs), None
                )
        except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, RecursionError) as error:
            print_diagnostic(f"pyrepnix: could not read history: {error}", file=sys.stderr)
            return EXIT_ERROR
        return 0
    if args.command in ("setup", "sync"):
        select = [i.strip() for arg in args.select for i in arg.split(",") if i.strip()] if args.select else None
        if select == []:
            parser.error("--select needs at least one provider id")
        if args.command == "sync":
            from pyrepnix.sync import run_sync

            return run_sync(
                [root / path for path in args.roots],
                select=select,
                dry_run=args.dry_run,
                ci=args.ci,
                yes=args.yes,
                render=lambda p: reporters.render_setup_plan(p, paint),
            )
    ctx = detect_repository(root)
    try:
        if args.command in ("check", "fix", "snapshot"):
            for diagnostic in ctx.diagnostics:
                if diagnostic.startswith("pyproject.toml"):
                    raise ConfigError(diagnostic)
        config = load_config(root, ctx.pyproject, [s.path for s in ctx.scopes])
        if args.command == "graph":
            from pyrepnix.repository.workspace import graph, render_graph

            data = graph(ctx)
            _emit(reporters.render_json(data) if args.format == "json" else render_graph(data), None)
            return 0
        if args.command == "check":
            config.strict |= args.strict
            config.workspace_enabled |= args.category == "monorepo"
            config.package_build |= args.build
            config.coverage_base = args.changed or None
        if getattr(args, "plugin", None):
            config.plugins = load_plugins(args.plugin, config)
        if getattr(args, "policy", None):
            from pyrepnix.config.organization import apply_policy

            config.organization_policy = apply_policy(config, args.policy, ctx=ctx)
            if args.command == "check":
                required = set(config.organization_policy["effective"]["required-categories"])
                required.update(
                    category
                    for modes in config.scope_modes.values()
                    for category, mode in modes.items()
                    if mode == "required"
                )
                if (
                    args.changed is not None
                    or args.probes is not None
                    or args.isolated_imports is not None
                    or (args.category and required - {args.category})
                ):
                    raise ConfigError(
                        "A partial run cannot verify this policy. Run check --policy FILE without filters."
                    )
            if config.organization_policy["violations"] and args.command == "check":
                raise ConfigError(" ".join(config.organization_policy["violations"]))
            if args.format != "json":
                print_diagnostic(
                    f"Policy {config.organization_policy['name']} {config.organization_policy['version']}",
                    file=sys.stderr,
                )
                for violation in config.organization_policy["violations"]:
                    print_diagnostic(violation, file=sys.stderr)
        if args.command == "categories":
            return _categories(config)
        if args.command == "explain" or (args.command == "audit" and args.scopes):
            from pyrepnix.audit import explain, render_insights, scope_report
            from pyrepnix.core.redaction import redact_text

            insights = explain(ctx, config, args.category) if args.command == "explain" else scope_report(ctx, config)
            if config.organization_policy:
                insights["organizationPolicy"] = config.organization_policy
            _emit(
                reporters.render_json(insights) if args.format == "json" else redact_text(render_insights(insights)),
                None,
            )
            return EXIT_ERROR if insights.get("missingRequired") or config.organization_policy.get("violations") else 0
        if args.command == "audit":
            report = run_audit(ctx, config)
    except ConfigError as error:
        print_diagnostic(f"pyrepnix: invalid configuration: {error}", file=sys.stderr)
        return EXIT_ERROR
    if args.command == "audit":
        if args.format == "json":
            audit_data = report.to_dict()
            if config.organization_policy:
                audit_data["organizationPolicy"] = config.organization_policy
            _emit(reporters.render_json(audit_data), None)
        elif args.format == "markdown":
            _emit(reporters.render_audit_markdown(report), None)
        else:
            _emit(reporters.render_audit(report, paint, details=args.details), None)
        return EXIT_ERROR if report.missing_required or config.organization_policy.get("violations") else 0

    if not ctx.is_python:
        print_diagnostic(
            "pyrepnix: no Python project found here (no pyproject.toml, setup.py, or .py files).", file=sys.stderr
        )
        return EXIT_ERROR
    if args.command == "snapshot":
        from pyrepnix.providers.regressions import RegressionError, write_api_snapshot

        try:
            path = write_api_snapshot(root, config, overwrite=args.overwrite)
        except (OSError, RegressionError, ValueError) as error:
            print_diagnostic(f"pyrepnix: could not save API snapshot: {error}", file=sys.stderr)
            return EXIT_ERROR
        print_diagnostic(f"Saved API snapshot to {path}")
        return 0
    if args.command == "fix":
        try:
            fixed = run_fix(ctx, config, args.category, check=not args.no_check)
        except BaselineError as error:
            print_diagnostic(f"pyrepnix: {error}", file=sys.stderr)
            return EXIT_ERROR
        if not fixed.fixers:
            print_diagnostic("Nothing to fix.")
            return 0
        for fixer in fixed.fixers:
            print_diagnostic(("ok  " if fixer.ok else "FAIL") + " " + fixer.message)
        if fixed.check is not None:
            _emit(reporters.render_check(fixed.check, paint), None)
        return fixed.exit_code

    if args.command == "setup":
        if args.interactive:
            from pyrepnix.interactive import run_interactive_setup

            return run_interactive_setup(ctx, config, render=lambda p: reporters.render_setup_plan(p, paint))
        try:
            if args.apply_plan is not None:
                setup_plan = load_saved_plan(ctx, config, args.apply_plan)
            else:
                setup_plan = build_plan(ctx, config, select, ci=args.ci)
        except SetupError as error:
            print_diagnostic(f"pyrepnix: {error}", file=sys.stderr)
            return EXIT_ERROR
        if not args.plan:
            return apply_plan(
                ctx, config, setup_plan, yes=args.yes, render=lambda p: reporters.render_setup_plan(p, paint)
            )
        if args.format == "json":
            _emit(reporters.render_json(setup_plan.to_dict()), None)
        else:
            _emit(reporters.render_setup_plan(setup_plan, paint), None)
        return 0

    changed = None
    selection = None
    if args.incremental:
        from pyrepnix.incremental import select as select_incremental

        try:
            selection = select_incremental(
                root, args.category, config.strict, not args.no_baseline, ctx=ctx, config=config
            )
        except ConfigError as error:
            print_diagnostic(f"pyrepnix: {error}", file=sys.stderr)
            return EXIT_ERROR
        changed = selection.paths
        config.coverage_base = selection.base
        print_diagnostic(f"Incremental: {selection.reason}", file=sys.stderr)
    elif args.changed is not None:
        try:
            changed = changed_files(root, args.changed or None, float(config.timeout_seconds))
        except ChangedFilesError as error:
            print_diagnostic(f"pyrepnix: {error}", file=sys.stderr)
            if args.changed in CATEGORY_IDS and not args.category:
                print_diagnostic(
                    f"To check a category, use `pyrepnix check {args.changed} --changed`.", file=sys.stderr
                )
            return EXIT_ERROR
    if args.plan:
        try:
            tasks, missing = plan_tasks(
                ctx, config, args.category, changed, args.isolated_imports, args.probes, preview=True
            )
            plan = preview(tasks, missing, changed, args.history)
            if selection:
                plan["incremental"] = {"base": selection.base, "reason": selection.reason}
            if config.organization_policy:
                plan["organizationPolicy"] = config.organization_policy
            _emit(reporters.render_json(plan) if args.format == "json" else render_preview(plan), args.output)
        except (ConfigError, OSError, ValueError, RecursionError) as error:
            print_diagnostic(f"pyrepnix: could not produce check plan: {error}", file=sys.stderr)
            return EXIT_ERROR
        blocked = any(row.get("blockedReason") for row in plan["tasks"])
        return EXIT_ERROR if missing or blocked or any(t.unavailable and not t.skip for t in tasks) else 0
    try:
        run = run_check(
            ctx,
            config,
            only=args.category,
            use_baseline=not (args.no_baseline or args.write_baseline),
            changed=changed,
            isolated_imports=args.isolated_imports,
            probes=args.probes,
            base=config.coverage_base,
            provenance=args.format == "json" or args.record or args.dashboard,
            cache=args.cache,
            verify_previous=args.write_baseline or args.prune_baseline,
        )
    except (ConfigError, BaselineError) as error:
        print_diagnostic(f"pyrepnix: {error}", file=sys.stderr)
        return EXIT_ERROR

    if args.record or args.dashboard:
        try:
            summary = history.summarize(run, config)
            previous = history.read(root, 19) if args.dashboard else []
            if args.record:
                history.record(root, summary)
            if args.dashboard:
                dashboard.display([summary, *previous], paint)
                return run.exit_code
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            print_diagnostic(f"pyrepnix: could not record or display check: {error}", file=sys.stderr)
            return EXIT_ERROR
    if args.write_baseline or args.prune_baseline:
        if run.exit_code == EXIT_ERROR:
            print_diagnostic(reporters.render_check(run, paint), file=sys.stderr)
            print_diagnostic("pyrepnix: Check incomplete. Baseline unchanged.", file=sys.stderr)
            return EXIT_ERROR
        try:
            count = write_baseline(root, config.baseline_path, run.results, prune_only=args.prune_baseline)
        except BaselineError as error:
            print_diagnostic(f"pyrepnix: {error}", file=sys.stderr)
            return EXIT_ERROR
        print_diagnostic(
            f"Wrote {count} finding{'s' if count != 1 else ''} to {config.baseline_path}.", file=sys.stderr
        )
        return 0

    if args.format == "json":
        payload = run.to_dict(only_new=args.only_new)
        if selection:
            payload["inputs"]["incremental"] = {"base": selection.base, "reason": selection.reason}
        text = reporters.render_json(payload)
    elif args.format == "editor":
        from pyrepnix.reporting.editor import render_editor

        text = render_editor(run, only_new=args.only_new)
    elif args.format == "html":
        from pyrepnix.reporting.html_report import render_html

        text = render_html(run, only_new=args.only_new)
    elif args.format == "sarif":
        text = reporters.render_sarif(run, only_new=args.only_new)
    elif args.format == "github":
        text = reporters.render_github(run, only_new=args.only_new)
    elif args.format == "markdown":
        text = reporters.render_markdown(run, only_new=args.only_new)
    else:
        text = reporters.render_check(run, paint, details=args.details, only_new=args.only_new)
    try:
        _emit(text, args.output)
        if args.format == "github":
            from pyrepnix.github_actions import append_step_summary

            append_step_summary(reporters.render_markdown(run, only_new=args.only_new))
    except OSError as error:
        print_diagnostic(f"pyrepnix: could not write report: {error}", file=sys.stderr)
        return EXIT_ERROR
    if args.output is not None and args.format != "text":
        print_diagnostic(reporters.render_check(run, paint, details=False, only_new=args.only_new), file=sys.stderr)
    if selection and run.exit_code == 0 and run.results and any(r.executed for r in run.results):
        selection.record(root)
    return run.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
