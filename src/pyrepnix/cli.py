"""Command-line interface: `pyrepnix audit` and `pyrepnix check`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pyrepnix import __version__
from pyrepnix.audit import run_audit
from pyrepnix.check import run_check
from pyrepnix.config.baseline import BaselineError, write_baseline
from pyrepnix.config.settings import ConfigError, load_config
from pyrepnix.core.categories import CATEGORY_IDS
from pyrepnix.fix import run_fix
from pyrepnix.reporting import reporters
from pyrepnix.reporting.terminal import Painter, use_color
from pyrepnix.repository.changes import ChangedFilesError, changed_files
from pyrepnix.repository.detect import detect_repository
from pyrepnix.setup import SetupError, apply_plan, build_plan, load_saved_plan

EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pyrepnix",
        description="Local-first repository health for Python projects: audit → check.",
        epilog="A Python port of RepNix (https://github.com/zakaihamilton/repnix).",
    )
    parser.add_argument("--version", action="version", version=f"pyrepnix {__version__}")
    parser.add_argument(
        "-C", "--cwd", type=Path, default=Path.cwd(), help="repository root (default: current directory)"
    )
    parser.add_argument("--no-color", action="store_true", help="disable colored output")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    audit = sub.add_parser("audit", help="see what the repository already checks and what is missing (read-only)")
    audit.add_argument("--details", action="store_true", help="show evidence for every detected provider")
    audit.add_argument("--format", choices=("text", "json", "markdown"), default="text")

    check = sub.add_parser("check", help="run every active health check and report one result")
    check.add_argument("category", nargs="?", choices=CATEGORY_IDS, metavar="category", help="run only this category")
    check.add_argument("--details", action="store_true", help="show findings, locations, and remediation")
    check.add_argument("--format", choices=("text", "json", "sarif", "github", "markdown"), default="text")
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

    fix = sub.add_parser("fix", help="run the fixers of the active tools, then re-check what they touched")
    fix.add_argument("category", nargs="?", choices=CATEGORY_IDS, metavar="category", help="fix only this category")
    fix.add_argument("--no-check", action="store_true", help="skip the re-check after fixing")

    setup = sub.add_parser("setup", help="plan the packages and [tool.X] sections the baseline checks need")
    setup.add_argument("--plan", action="store_true", help="print the setup plan without changing anything")
    setup.add_argument("--format", choices=("text", "json"), default=None, help="plan format (only with --plan)")
    setup.add_argument("--select", help="comma-separated provider ids to plan instead of the baseline")
    setup.add_argument("--apply-plan", type=Path, metavar="FILE", help="apply a plan saved with --plan --format json")
    setup.add_argument("--yes", action="store_true", help="apply the plan without asking")

    sub.add_parser("categories", help="list health categories")
    return parser


def _emit(text: str, output: Path | None) -> None:
    if output is not None:
        output.write_text(text + "\n", encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "setup" and args.format is not None and not args.plan:
        parser.error("--format is only accepted with --plan")
    if args.command == "setup" and args.yes and args.plan:
        parser.error("--yes cannot be combined with --plan")
    if args.command == "setup" and args.apply_plan is not None and (args.plan or args.select):
        parser.error("--apply-plan cannot be combined with --plan or --select")
    if args.command == "check" and args.changed is not None and (args.write_baseline or args.prune_baseline):
        parser.error("--changed cannot be combined with --write-baseline or --prune-baseline")
    if args.command == "check" and args.category and (args.write_baseline or args.prune_baseline):
        parser.error("a category cannot be combined with --write-baseline or --prune-baseline")
    if args.command == "categories":
        from pyrepnix.core.categories import CATEGORIES

        for cid, (label, description) in CATEGORIES.items():
            print(f"{cid:<18}{label}: {description}")
        return 0

    root = args.cwd.resolve()
    if not root.is_dir():
        print(f"pyrepnix: {root} is not a directory", file=sys.stderr)
        return EXIT_ERROR
    ctx = detect_repository(root)
    try:
        config = load_config(root, ctx.pyproject, [s.path for s in ctx.scopes])
    except ConfigError as error:
        print(f"pyrepnix: invalid configuration: {error}", file=sys.stderr)
        return EXIT_ERROR
    paint = Painter(use_color() and not args.no_color and getattr(args, "output", None) is None)

    if args.command == "audit":
        report = run_audit(ctx, config)
        if args.format == "json":
            _emit(reporters.render_json(report.to_dict()), None)
        elif args.format == "markdown":
            _emit(reporters.render_audit_markdown(report), None)
        else:
            _emit(reporters.render_audit(report, paint, details=args.details), None)
        return EXIT_ERROR if report.missing_required else 0

    if not ctx.is_python:
        print("pyrepnix: no Python project found here (no pyproject.toml, setup.py, or .py files).", file=sys.stderr)
        return EXIT_ERROR
    if args.command == "fix":
        try:
            fixed = run_fix(ctx, config, args.category, check=not args.no_check)
        except BaselineError as error:
            print(f"pyrepnix: {error}", file=sys.stderr)
            return EXIT_ERROR
        if not fixed.fixers:
            print("Nothing to fix.")
            return 0
        for fixer in fixed.fixers:
            print(("ok  " if fixer.ok else "FAIL") + " " + fixer.message)
        if fixed.check is not None:
            _emit(reporters.render_check(fixed.check, paint), None)
        return fixed.exit_code

    if args.command == "setup":
        select = [i.strip() for i in args.select.split(",") if i.strip()] if args.select else None
        if select == []:
            parser.error("--select needs at least one provider id")
        try:
            if args.apply_plan is not None:
                setup_plan = load_saved_plan(ctx, config, args.apply_plan)
            else:
                setup_plan = build_plan(ctx, config, select)
        except SetupError as error:
            print(f"pyrepnix: {error}", file=sys.stderr)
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
    if args.changed is not None:
        try:
            changed = changed_files(root, args.changed or None, float(config.timeout_seconds))
        except ChangedFilesError as error:
            print(f"pyrepnix: {error}", file=sys.stderr)
            return EXIT_ERROR
    try:
        run = run_check(
            ctx,
            config,
            only=args.category,
            use_baseline=not (args.no_baseline or args.write_baseline),
            changed=changed,
        )
    except BaselineError as error:
        print(f"pyrepnix: {error}", file=sys.stderr)
        return EXIT_ERROR

    if args.write_baseline or args.prune_baseline:
        if run.exit_code == EXIT_ERROR:
            print(reporters.render_check(run, paint), file=sys.stderr)
            print("pyrepnix: Check incomplete. Baseline unchanged.", file=sys.stderr)
            return EXIT_ERROR
        try:
            count = write_baseline(root, config.baseline_path, run.results, prune_only=args.prune_baseline)
        except BaselineError as error:
            print(f"pyrepnix: {error}", file=sys.stderr)
            return EXIT_ERROR
        print(f"Wrote {count} finding{'s' if count != 1 else ''} to {config.baseline_path}.", file=sys.stderr)
        return 0

    if args.format == "json":
        text = reporters.render_json(run.to_dict())
    elif args.format == "sarif":
        text = reporters.render_sarif(run)
    elif args.format == "github":
        text = reporters.render_github(run)
    elif args.format == "markdown":
        text = reporters.render_markdown(run, only_new=args.only_new)
    else:
        text = reporters.render_check(run, paint, details=args.details, only_new=args.only_new)
    _emit(text, args.output)
    if args.output is not None and args.format != "text":
        print(reporters.render_check(run, paint, details=False, only_new=args.only_new), file=sys.stderr)
    return run.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
