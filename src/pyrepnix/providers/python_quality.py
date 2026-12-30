"""Optional source-only Python quality checks using the standard library AST."""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, Provider, RunInput
from pyrepnix.repository.scopes import scope_of


def _trees(inp: RunInput, provider: str, category: str) -> tuple[dict[str, ast.Module], Outcome]:
    trees = {}
    outcome = Outcome()
    selected = {Path(file).as_posix() for file in inp.paths} if inp.paths is not None else None
    for file in sorted(inp.ctx.source_files):
        if not file.endswith(".py"):
            continue
        if inp.scope is not None and scope_of(file, inp.ctx.scopes) != inp.scope:
            continue
        if selected is not None and file not in selected:
            continue
        path = inp.ctx.root / file
        try:
            if not path.resolve().is_relative_to(inp.ctx.root):
                raise ValueError("source resolves outside the repository")
            trees[file] = ast.parse(path.read_bytes(), filename=file)
        except (OSError, SyntaxError, ValueError, RecursionError) as error:
            outcome.findings.append(
                Finding(
                    provider,
                    category,
                    "analysis-failed",
                    "error",
                    f"Cannot analyze Python source: {error}",
                    file=file,
                    line=getattr(error, "lineno", None) or 1,
                )
            )
    return trees, outcome


class _Complexity(ast.NodeVisitor):
    def __init__(self) -> None:
        self.value = 1

    def generic_visit(self, node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            return
        if isinstance(node, (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler)):
            self.value += 1
        elif isinstance(node, ast.BoolOp):
            self.value += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            self.value += 1 + len(node.ifs)
        elif isinstance(node, ast.match_case) and (
            not isinstance(node.pattern, ast.MatchAs) or node.pattern.pattern is not None or node.guard
        ):
            self.value += 1
        super().generic_visit(node)


def _complexity(inp: RunInput) -> Outcome:
    trees, outcome = _trees(inp, "complexity", "lint")
    limit = inp.config.max_complexity
    for file, tree in trees.items():
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            counter = _Complexity()
            for statement in node.body:
                counter.visit(statement)
            if counter.value > limit:
                outcome.findings.append(
                    Finding(
                        "complexity",
                        "lint",
                        "high-complexity",
                        "warning",
                        f"{node.name} has cyclomatic complexity {counter.value} (maximum {limit}).",
                        file=file,
                        line=node.lineno,
                        column=node.col_offset + 1,
                        remediation="Extract cohesive helpers or simplify the branching.",
                        metadata={"complexity": counter.value, "maximum": limit},
                    )
                )
    return outcome


def _statement_runs(tree: ast.Module) -> Iterator[list[ast.stmt]]:
    for node in ast.walk(tree):
        for _, value in ast.iter_fields(node):
            if not isinstance(value, list) or not value or not all(isinstance(item, ast.stmt) for item in value):
                continue
            run: list[ast.stmt] = []
            for stmt in value:
                if isinstance(
                    stmt, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ) or (
                    isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Constant)
                    and isinstance(stmt.value.value, str)
                ):
                    if run:
                        yield run
                    run = []
                else:
                    run.append(stmt)
            if run:
                yield run


# Bound the number of indexed statement comparisons and containment checks.
# A dense repetitive repository can otherwise require billions of comparisons.
_DUPLICATE_WORK_LIMIT = 250_000
_DUPLICATE_LIMIT_MESSAGE = "Duplicate-block analysis exceeded its comparison limit; results are incomplete."


def _duplicate_blocks(inp: RunInput) -> Outcome:
    trees, outcome = _trees(inp, "duplicate-blocks", "duplication")
    minimum = inp.config.min_duplicate_lines
    work = 0
    # Index only the shortest qualifying window at each start. Extend a matching
    # pair to report its maximal common sequence, avoiding overlapping subreports.
    runs: list[tuple[str, list[ast.stmt], list[str]]] = []
    windows: dict[tuple[str, ...], list[tuple[int, int]]] = defaultdict(list)
    for file, tree in trees.items():
        for statements in _statement_runs(tree):
            keys = [ast.dump(stmt) for stmt in statements]
            index = len(runs)
            runs.append((file, statements, keys))
            line_counts = [len(ast.unparse(stmt).splitlines()) for stmt in statements]
            for start in range(len(statements)):
                total = 0
                for end in range(start, len(statements)):
                    work += 1
                    if work > _DUPLICATE_WORK_LIMIT:
                        outcome.error = _DUPLICATE_LIMIT_MESSAGE
                        return outcome
                    total += line_counts[end]
                    if total >= minimum:
                        windows[tuple(keys[start : end + 1])].append((index, start))
                        break
    covered: dict[tuple[str, str], list[tuple[int, int, int, int]]] = defaultdict(list)
    candidates = []
    for occurrences in windows.values():
        for position, (left, start) in enumerate(occurrences):
            afile, a, ak = runs[left]
            for next_position in range(position + 1, len(occurrences)):
                right, other = occurrences[next_position]
                work += 1
                if work > _DUPLICATE_WORK_LIMIT:
                    outcome.error = _DUPLICATE_LIMIT_MESSAGE
                    return outcome
                bfile, b, bk = runs[right]
                if start and other and ak[start - 1] == bk[other - 1]:
                    continue
                length = 0
                while (
                    start + length < len(ak) and other + length < len(bk) and ak[start + length] == bk[other + length]
                ):
                    length += 1
                    work += 1
                    if work > _DUPLICATE_WORK_LIMIT:
                        outcome.error = _DUPLICATE_LIMIT_MESSAGE
                        return outcome
                begin_a, end_a = a[start].lineno, a[start + length - 1].end_lineno or a[start].lineno
                begin_b, end_b = b[other].lineno, b[other + length - 1].end_lineno or b[other].lineno
                if (afile, begin_a) > (bfile, begin_b):
                    afile_ordered, bfile_ordered = bfile, afile
                    begin_a, begin_b, end_a, end_b = begin_b, begin_a, end_b, end_a
                else:
                    afile_ordered, bfile_ordered = afile, bfile
                if afile_ordered == bfile_ordered and end_a >= begin_b:
                    continue
                candidates.append((afile_ordered, bfile_ordered, begin_a, end_a, begin_b, end_b))
    for afile, bfile, begin_a, end_a, begin_b, end_b in sorted(
        set(candidates), key=lambda c: (c[0], c[1], c[2], -c[3], c[4], -c[5])
    ):
        work += len(covered[(afile, bfile)])
        if work > _DUPLICATE_WORK_LIMIT:
            outcome.error = _DUPLICATE_LIMIT_MESSAGE
            return outcome
        if any(a <= begin_a <= end_a <= z and b <= begin_b <= end_b <= y for a, z, b, y in covered[(afile, bfile)]):
            continue
        covered[(afile, bfile)].append((begin_a, end_a, begin_b, end_b))
        outcome.findings.append(
            Finding(
                "duplicate-blocks",
                "duplication",
                "duplicate-block",
                "warning",
                f"Lines {begin_b}–{end_b} repeat {afile}:{begin_a}–{end_a}.",
                file=bfile,
                line=begin_b,
                remediation="Extract the common code into a shared helper.",
                metadata={
                    "otherFile": afile,
                    "otherLine": begin_a,
                    "otherEndLine": end_a,
                    "endLine": end_b,
                    "fingerprint": f"{afile}:{begin_a}",
                },
            )
        )
    return outcome


def _module_name(file: str, inp: RunInput) -> str:
    path = Path(file).relative_to(scope_of(file, inp.ctx.scopes) or ".")
    parts = list(path.with_suffix("").parts)
    if parts[0] == "src" and len(parts) > 1:
        parts.pop(0)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imports(tree: ast.Module, module: str, package: bool) -> Iterator[tuple[str, int]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = module.split(".") if package else module.split(".")[:-1]
                if node.level > len(parts):
                    continue
                prefix = parts[: len(parts) - node.level + 1]
                base = ".".join([*prefix, *([base] if base else [])])
            if base:
                yield base, node.lineno
                yield from ((f"{base}.{alias.name}", node.lineno) for alias in node.names)


def _import_cycles(inp: RunInput) -> Outcome:
    trees, outcome = _trees(inp, "import-cycles", "architecture")
    modules: dict[str, list[str]] = defaultdict(list)
    for file in trees:
        modules[_module_name(file, inp)].append(file)
    # Ambiguous names (e.g. two workspace members with the same module) cannot
    # be resolved safely without importing the project.
    edges: dict[str, dict[str, int]] = {name: {} for name, files in modules.items() if name and len(files) == 1}
    for module in edges:
        file = modules[module][0]
        for target, line in _imports(trees[file], module, Path(file).name == "__init__.py"):
            # Package initializers are dependencies too, except the importing
            # package itself when it refers to its children.
            parts = target.split(".")
            for depth in range(1, len(parts) + 1):
                name = ".".join(parts[:depth])
                if name in edges and name != module and not module.startswith(name + "."):
                    edges[module][name] = min(edges[module].get(name, line), line)
    for component in _components(edges):
        if len(component) < 2:
            continue
        start = min(component)
        neighbor = min(component.intersection(edges[start]))
        route = [start, *_cycle_path(edges, component, neighbor, start)]
        outcome.findings.append(
            Finding(
                "import-cycles",
                "architecture",
                "import-cycle",
                "warning",
                f"Local import cycle: {' -> '.join(route)}.",
                file=modules[start][0],
                line=edges[start][neighbor],
                remediation="Move shared definitions to a separate module or invert the dependency.",
                metadata={"cycle": route, "modules": sorted(component)},
            )
        )
    return outcome


def _components(edges: dict[str, dict[str, int]]) -> Iterator[set[str]]:
    """Two iterative depth-first passes (Kosaraju's algorithm)."""
    reverse: dict[str, list[str]] = {name: [] for name in edges}
    for source, targets in edges.items():
        for target in targets:
            reverse[target].append(source)
    seen: set[str] = set()
    finished: list[str] = []
    for root in edges:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(edges[root]))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                stack.pop()
                finished.append(node)
            elif child not in seen:
                seen.add(child)
                stack.append((child, iter(edges[child])))
    seen.clear()
    for root in reversed(finished):
        if root in seen:
            continue
        seen.add(root)
        component = {root}
        pending = [root]
        while pending:
            for child in reverse[pending.pop()]:
                if child not in seen:
                    seen.add(child)
                    component.add(child)
                    pending.append(child)
        yield component


def _cycle_path(edges: dict[str, dict[str, int]], component: set[str], start: str, end: str) -> list[str]:
    parents: dict[str, str | None] = {start: None}
    pending = [start]
    while end not in parents:
        node = pending.pop()
        for child in sorted(edges[node], reverse=True):
            if child in component and child not in parents:
                parents[child] = node
                pending.append(child)
    route = [end]
    parent = parents[end]
    while parent is not None:
        route.append(parent)
        parent = parents[parent]
    return route[::-1]


QUALITY_PROVIDERS = (
    Provider(
        "complexity",
        "Python complexity",
        "lint",
        (),
        None,
        "Checks function cyclomatic complexity.",
        "",
        _complexity,
        priority="advanced",
        applies=lambda ctx: False,
        applies_by_config=lambda config: "complexity" in config.quality_tools,
        configured_check=lambda ctx, config: "complexity" in config.quality_tools,
        file_types=(".py",),
    ),
    Provider(
        "duplicate-blocks",
        "Python duplicate blocks",
        "duplication",
        (),
        None,
        "Finds repeated Python statement blocks.",
        "",
        _duplicate_blocks,
        priority="advanced",
        applies=lambda ctx: False,
        applies_by_config=lambda config: "duplicate-blocks" in config.quality_tools,
        configured_check=lambda ctx, config: "duplicate-blocks" in config.quality_tools,
    ),
    Provider(
        "import-cycles",
        "Python import cycles",
        "architecture",
        (),
        None,
        "Finds cycles between local Python modules.",
        "",
        _import_cycles,
        priority="advanced",
        applies=lambda ctx: False,
        applies_by_config=lambda config: "import-cycles" in config.quality_tools,
        configured_check=lambda ctx, config: "import-cycles" in config.quality_tools,
    ),
)
