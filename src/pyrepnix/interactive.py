"""Choose additional quality tools in a terminal, then preview the exact setup plan."""

from __future__ import annotations

import sys
from collections.abc import Callable

from pyrepnix.audit import REASONS, scope_report
from pyrepnix.config.settings import Config
from pyrepnix.providers.base import REPLACED_BY_TEST_COMMAND, detect
from pyrepnix.providers.catalog import PROVIDERS
from pyrepnix.reporting.diagnostics import print_diagnostic
from pyrepnix.repository.detect import RepositoryContext
from pyrepnix.setup import SetupError, SetupPlan, apply_plan, build_plan, prepare_plan


def run_interactive_setup(ctx: RepositoryContext, config: Config, *, render: Callable[[SetupPlan], str]) -> int:
    if not sys.stdin.isatty():
        print_diagnostic(
            "pyrepnix: --interactive requires a terminal; use --select or --plan instead.", file=sys.stderr
        )
        return 2

    inventory = scope_report(ctx, config)
    print_diagnostic(f"1. Project inventory   {ctx.root.name}   {ctx.env_manager}   {len(ctx.scopes)} scopes")
    for scope in inventory["scopes"][:8]:
        roles = ", ".join([*scope["roles"], *scope["frameworks"]])
        print_diagnostic(
            f"   {scope['path']}   {roles}   {scope['pythonFiles']} source files   {scope['testFiles']} test files"
        )
    if len(ctx.scopes) > 8:
        print_diagnostic("   Run pyrepnix audit --scopes for the full inventory.")
    if inventory["missingRequired"]:
        print_diagnostic("   Required gaps   " + ", ".join(inventory["missingRequired"]))
    if ctx.frameworks:
        suggestions = {
            "django": "django-check, django-migrations",
            "flask": "flask-routes",
            "fastapi": "fastapi-routes",
        }
        for framework in ctx.frameworks:
            if framework in suggestions:
                print_diagnostic(f"   Optional framework checks for {framework}   {suggestions[framework]}")
    baseline = build_plan(ctx, config, None)
    candidates = [
        provider
        for provider in PROVIDERS
        if provider.applies(ctx)
        and not provider.builtin
        and provider.id not in config.disabled_providers
        and not (config.test_command and provider.id in REPLACED_BY_TEST_COMMAND)
        and any(config.mode(category) != "off" for category in provider.categories)
        and not detect(provider, ctx, config).active
    ]
    if not candidates:
        print_diagnostic("No additional applicable tools to select.")
        return 0
    default = [p.id for p in candidates if p.id in baseline.providers]
    ids = [p.id for p in candidates]
    print_diagnostic("2. Choose tools to set up")
    for index, provider in enumerate(candidates, 1):
        recommended = " (recommended)" if provider.id in default else ""
        print_diagnostic(f"  {index:2}. {provider.id}{recommended} [{provider.category}] — {provider.description}")
    print_diagnostic("Enter provider IDs or numbers separated by spaces or commas.")
    print_diagnostic(f"Press Enter to select {', '.join(default) or 'no tools'}, or enter q to cancel.")
    print_diagnostic("Type why ID for guidance, preview ID ... to inspect a plan, or gaps for ranked suggestions.")
    while True:
        try:
            answer = input("Tools: ").strip()
        except (EOFError, KeyboardInterrupt):
            print_diagnostic()
            return 1
        if answer.lower() == "q":
            return 1
        if answer == "gaps":
            for item in inventory["recommendations"][:12]:
                print_diagnostic(f"  {item['scope']}  {item['provider']}  {item['reason']}")
            continue
        if answer.startswith("why "):
            key = answer[4:].strip()
            choice = next((item for item in candidates if item.id == key), None)
            if choice is None:
                print_diagnostic(f"Unknown tool {key}. Choose an ID above.")
            else:
                print_diagnostic(f"{choice.name}  {REASONS[choice.category]}\n{choice.docs}")
            continue
        preview = answer == "preview" or answer.startswith("preview ")
        if preview:
            answer = answer[7:].strip()
        selected = list(default) if not answer else []
        unknown = []
        for token in answer.replace(",", " ").split():
            if token.isdecimal() and len(token) <= len(str(len(ids))) and 1 <= int(token) <= len(ids):
                selected.append(ids[int(token) - 1])
            elif token in ids:
                selected.append(token)
            else:
                unknown.append(token)
        if unknown or (answer and not selected):
            print_diagnostic(f"Invalid tool selection: {', '.join(unknown) or answer}. Try again.", file=sys.stderr)
            continue
        try:
            plan = build_plan(ctx, config, selected)
            prepare_plan(ctx, plan, require_installer=False)
        except SetupError as error:
            print_diagnostic(f"pyrepnix: {error}", file=sys.stderr)
            continue
        if preview:
            print_diagnostic(render(plan))
            continue
        print_diagnostic("3. Review packages, configuration and manual steps")
        code = apply_plan(ctx, config, plan, yes=False, render=render)
        if code == 0:
            print_diagnostic("4. Verify your setup with pyrepnix check --details")
        return code
