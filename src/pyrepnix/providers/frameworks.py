"""Opt-in framework diagnostics with static route inspection."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from pyrepnix.core.models import Finding, Severity
from pyrepnix.providers.base import Outcome, Provider, RunInput, Runner
from pyrepnix.providers.execution import _failed_to_run, _python
from pyrepnix.runners.command import run_command

DJANGO_MESSAGE = re.compile(r"^\s*(.*?)\s*\(([A-Za-z0-9_.]+\.[EWCID]\d+)\)\s*(.*)$", re.MULTILINE)
HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})


def _finding(
    provider: str, kind: str, message: str, remediation: str, *, severity: Severity = "error", **location: str | int
) -> Finding:
    return Finding(
        provider,
        "framework",
        kind,
        severity,
        message,
        rule_id=f"{provider}/{kind}",
        remediation=remediation,
        file=str(location["file"]),
        line=int(location["line"]) if "line" in location else None,
    )


def _django(inp: RunInput, migrations: bool) -> Outcome:
    candidates = [
        inp.ctx.root / file
        for file in inp.ctx.files
        if Path(file).name == "manage.py" and (inp.ctx.root / file).is_relative_to(inp.cwd)
    ]
    if len(candidates) != 1:
        return Outcome(
            error="Expected exactly one manage.py in this scope; use -C to select the Django project directory."
        )
    manage = candidates[0]
    if not manage.is_file() or not manage.resolve().is_relative_to(inp.ctx.root):
        return Outcome(error="manage.py must be a readable file inside the repository.")
    args = (
        ["makemigrations", "--check", "--dry-run", "--noinput"]
        if migrations
        else ["check", "--deploy", "--fail-level", "WARNING"]
    )
    result = run_command([_python(inp.ctx), "-B", str(manage), *args], manage.parent, inp.timeout)
    outcome = Outcome(commands=[result])
    error = _failed_to_run(result, "Django")
    if error or result.truncated:
        outcome.error = error or "Django output was truncated."
        return outcome
    file = manage.relative_to(inp.ctx.root).as_posix()
    if migrations:
        if result.exit_code == 0 and "No changes detected" in result.output:
            return outcome
        if result.exit_code == 1 and re.search(r"^Migrations for ", result.output, re.MULTILINE):
            outcome.findings.append(
                _finding(
                    "django-migrations",
                    "migration-drift",
                    result.output.strip(),
                    "Generate and review migrations locally, then commit the migration files.",
                    file=file,
                )
            )
            return outcome
    else:
        for subject, code, detail in DJANGO_MESSAGE.findall(result.output):
            outcome.findings.append(
                _finding(
                    "django-check",
                    code,
                    f"{subject} {detail}".strip(),
                    f"Review Django system check {code} and update the deployment settings.",
                    file=file,
                )
            )
        if result.exit_code in (0, 1) and outcome.findings:
            return outcome
        if result.exit_code == 0 and "System check identified no issues" in result.output:
            return outcome
    outcome.error = f"Django did not produce usable check evidence (exit {result.exit_code}). {result.output[-2000:]}"
    return outcome


def _name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_name(node.value)}.{node.attr}"
    return ""


def _route_objects(tree: ast.Module, framework: str) -> set[str]:
    constructors = {"FastAPI", "APIRouter"} if framework == "fastapi" else {"Flask", "Blueprint"}
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == framework and not node.level:
            names.update(alias.asname or alias.name for alias in node.names if alias.name in constructors)
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == framework:
                    names.update(f"{alias.asname or framework}.{constructor}" for constructor in constructors)
    return names


def _registrations(
    body: list[ast.stmt], constructors: set[str], inherited: dict[str, int] | None = None
) -> list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, dict[str, int]]]:
    objects = dict(inherited or {})
    registrations = []
    for node in body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                if isinstance(node.value, ast.Call) and _name(node.value.func) in constructors:
                    objects[target.id] = node.lineno
                elif node.value is not None:
                    objects.pop(target.id, None)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            registrations.append((node, dict(objects)))
            local = {
                name: identity
                for name, identity in objects.items()
                if name not in {arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
            }
            registrations.extend(_registrations(node.body, constructors, local))
    return registrations


def _literal_paths(call: ast.Call, framework: str) -> list[str]:
    keyword = "path" if framework == "fastapi" else "rule"
    path = call.args[0] if call.args else next((item.value for item in call.keywords if item.arg == keyword), None)
    return [path.value] if isinstance(path, ast.Constant) and isinstance(path.value, str) else []


def _methods(call: ast.Call, method: str, framework: str) -> set[str]:
    if method in HTTP_METHODS:
        return {method.upper()}
    expression = next((item.value for item in call.keywords if item.arg == "methods"), None)
    if expression is None:
        return {"GET"} if framework == "flask" else set()
    if isinstance(expression, (ast.List, ast.Tuple, ast.Set)) and all(
        isinstance(item, ast.Constant) and isinstance(item.value, str) for item in expression.elts
    ):
        return {
            item.value.upper()
            for item in expression.elts
            if isinstance(item, ast.Constant) and isinstance(item.value, str)
        }
    return set()


def _routes(inp: RunInput, framework: str) -> Outcome:
    provider = f"{framework}-routes"
    outcome = Outcome()
    count = 0
    for file in inp.ctx.source_files:
        path = inp.ctx.root / file
        if not file.endswith(".py") or not path.is_relative_to(inp.cwd):
            continue
        try:
            if not path.resolve().is_relative_to(inp.ctx.root) or path.stat().st_size > 1024 * 1024:
                raise ValueError("outside repository or over inspection size limit")
            tree = ast.parse(path.read_bytes())
        except (OSError, SyntaxError, ValueError, RecursionError) as exc:
            return Outcome(error=f"Could not inspect {file}: {exc}")
        constructors = _route_objects(tree, framework)
        seen: dict[tuple[int, str, str], int] = {}
        for node, objects in _registrations(tree.body, constructors):
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                    continue
                obj = _name(decorator.func.value)
                method = decorator.func.attr
                general = "api_route" if framework == "fastapi" else "route"
                if obj not in objects or method not in HTTP_METHODS | {general}:
                    continue
                paths = _literal_paths(decorator, framework)
                methods = _methods(decorator, method, framework)
                if not paths or not methods:
                    return Outcome(error=f"Dynamic route at {file}:{decorator.lineno} prevents static verification.")
                count += 1
                for route in paths:
                    for verb in sorted(methods):
                        key = (objects[obj], verb, route)
                        if key in seen:
                            outcome.findings.append(
                                _finding(
                                    provider,
                                    "duplicate-route",
                                    f"{verb} {route} duplicates the route on line {seen[key]}.",
                                    "Remove the duplicate or assign a distinct route.",
                                    file=file,
                                    line=decorator.lineno,
                                )
                            )
                        else:
                            seen[key] = decorator.lineno
                    pattern = r"\{(\w+)(?::[^}]+)?\}" if framework == "fastapi" else r"<(?:[^:>]+:)?(\w+)>"
                    params = set(re.findall(pattern, route))
                    arguments = {arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
                    if node.args.kwarg is None:
                        for param in sorted(params - arguments):
                            outcome.findings.append(
                                _finding(
                                    provider,
                                    "missing-path-parameter",
                                    f"Route {route} declares {param!r}, absent from handler {node.name}.",
                                    f"Verify whether {param} is consumed by the handler or a dependency.",
                                    severity="info" if framework == "fastapi" else "error",
                                    file=file,
                                    line=decorator.lineno,
                                )
                            )
    if not count:
        return Outcome(error=f"No literal {framework} routes on locally constructed app/router objects were found.")
    outcome.message = f"Inspected {count} literal {framework} route declarations."
    return outcome


def _provider(identifier: str, name: str, run: Runner, description: str, docs: str) -> Provider:
    return Provider(
        id=identifier,
        name=name,
        category="framework",
        packages=(),
        binary=None,
        description=description,
        docs=docs,
        run=run,
        applies=lambda ctx: False,
        applies_by_config=lambda config: identifier in config.framework_tools,
        configured_check=lambda ctx, config: identifier in config.framework_tools,
    )


FRAMEWORK_PROVIDERS = (
    _provider(
        "django-check",
        "Django deployment checks",
        lambda inp: _django(inp, False),
        "Runs Django deployment system checks.",
        "https://docs.djangoproject.com/en/stable/ref/django-admin/#check",
    ),
    _provider(
        "django-migrations",
        "Django migration drift",
        lambda inp: _django(inp, True),
        "Checks for missing migrations without creating files.",
        "https://docs.djangoproject.com/en/stable/ref/django-admin/#makemigrations",
    ),
    _provider(
        "fastapi-routes",
        "FastAPI route contracts",
        lambda inp: _routes(inp, "fastapi"),
        "Inspects literal routes for duplicate registrations and missing handler parameters.",
        "https://fastapi.tiangolo.com/tutorial/path-params/",
    ),
    _provider(
        "flask-routes",
        "Flask route contracts",
        lambda inp: _routes(inp, "flask"),
        "Inspects literal routes for duplicate registrations and missing handler parameters.",
        "https://flask.palletsprojects.com/en/stable/quickstart/#routing",
    ),
)
