"""Public API snapshots and compatibility checks from Python source."""

from __future__ import annotations

import ast
import json
import os
import tokenize
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pyrepnix.config.settings import Config
from pyrepnix.core.models import Finding
from pyrepnix.providers.base import Outcome, RunInput
from pyrepnix.providers.regression_data import RegressionError, inside, read_json
from pyrepnix.repository.detect import IGNORED_DIRS
from pyrepnix.repository.files import write_atomic

API_ID = "api-compatibility"
SNAPSHOT_KIND = "pyrepnix-api-snapshot"


def _expr(node: ast.expr | None) -> str | None:
    return ast.unparse(node) if node is not None else None


@dataclass(frozen=True)
class Parameter:
    name: str
    kind: str
    annotation: str | None
    default: str | None


@dataclass(frozen=True)
class Symbol:
    file: str
    kind: str
    parameters: tuple[Parameter, ...] = ()
    annotation: str | None = None
    binding: str | None = None


@dataclass
class Module:
    file: str
    symbols: dict[str, Symbol]
    imports: dict[str, str] = field(default_factory=dict)
    exports: set[str] = field(default_factory=set)


def _parameters(arguments: ast.arguments) -> tuple[Parameter, ...]:
    positional = arguments.posonlyargs + arguments.args
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults)
    params = [
        Parameter(
            arg.arg,
            "positional-only" if i < len(arguments.posonlyargs) else "positional-or-keyword",
            _expr(arg.annotation),
            _expr(defaults[i]),
        )
        for i, arg in enumerate(positional)
    ]
    if arguments.vararg is not None:
        params.append(Parameter(arguments.vararg.arg, "var-positional", _expr(arguments.vararg.annotation), None))
    params.extend(
        Parameter(arg.arg, "keyword-only", _expr(arg.annotation), _expr(default))
        for arg, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True)
    )
    if arguments.kwarg is not None:
        params.append(Parameter(arguments.kwarg.arg, "var-keyword", _expr(arguments.kwarg.annotation), None))
    return tuple(params)


def _decorator_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    return {ast.unparse(d).rsplit(".", 1)[-1] for d in node.decorator_list}


def _public(name: str, in_class: bool = False) -> bool:
    return not name.startswith("_") or (in_class and name.startswith("__") and name.endswith("__"))


def _definitions(body: list[ast.stmt], file: str, *, in_class: bool = False) -> dict[str, Symbol]:
    symbols: dict[str, Symbol] = {}
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            decorators = _decorator_names(node)
            binding = None
            if in_class:
                binding = next(
                    (d for d in ("staticmethod", "classmethod", "property", "setter", "deleter") if d in decorators),
                    "method",
                )
            name = f"{node.name}.{binding}" if binding in ("setter", "deleter") else node.name
            symbols[name] = Symbol(
                file,
                "async-function" if isinstance(node, ast.AsyncFunctionDef) else "function",
                _parameters(node.args),
                _expr(node.returns),
                binding,
            )
        elif isinstance(node, ast.ClassDef):
            symbols[node.name] = Symbol(file, "class")
            symbols.update(
                {
                    f"{node.name}.{name}": symbol
                    for name, symbol in _definitions(node.body, file, in_class=True).items()
                    if _public(name.split(".")[0], True)
                }
            )
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            symbols[node.target.id] = Symbol(file, "attribute", annotation=_expr(node.annotation))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    symbols[target.id] = Symbol(file, "attribute")
    return symbols


def _package_parts(directory: Path, root: Path) -> tuple[str, ...]:
    parts: list[str] = []
    while directory != root and (directory / "__init__.py").is_file():
        parts.insert(0, directory.name)
        directory = directory.parent
    return tuple(parts)


def _sources(root: Path, paths: list[str], *, allow_missing: bool) -> dict[str, Path]:
    if not paths:
        raise RegressionError("Configure api-compatibility.paths with the Python package or module paths to snapshot.")
    files: dict[str, Path] = {}

    def add(path: Path, module: str) -> None:
        inside(root, path.relative_to(root).as_posix())
        if module in files and files[module] != path:
            raise RegressionError(f"Multiple source files resolve to the API module {module!r}.")
        files[module] = path

    def walk_error(error: OSError) -> None:
        raise RegressionError(f"Could not list API source files: {error}") from error

    for relative in sorted(set(paths)):
        path = inside(root, relative)
        if not path.exists() and allow_missing:
            continue
        if path.is_file() and path.suffix == ".py":
            suffix = () if path.stem == "__init__" else (path.stem,)
            add(path, ".".join((*_package_parts(path.parent, root), *suffix)) or path.parent.name)
            continue
        if not path.is_dir():
            raise RegressionError(f"API source path is not a Python file or directory: {relative}")
        package = _package_parts(path, root)
        for folder, dirs, names in os.walk(path, onerror=walk_error):
            dirs[:] = sorted(
                d for d in dirs if d not in IGNORED_DIRS and not d.startswith(".") and not d.endswith(".egg-info")
            )
            for name in sorted(names):
                if not name.endswith(".py"):
                    continue
                source = Path(folder) / name
                suffix = () if name == "__init__.py" else (source.stem,)
                parts = (*package, *source.parent.relative_to(path).parts, *suffix)
                add(source, ".".join(parts) or path.name)
    return files


def _static_all(tree: ast.Module, file: str) -> set[str] | None:
    names: set[str] | None = None
    for node in tree.body:
        value: ast.expr | None = None
        if (
            isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets)
        ) or (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "__all__"):
            value = node.value
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id == "__all__":
            if not isinstance(node.op, ast.Add) or names is None:
                raise RegressionError(f"Unsupported __all__ declaration in {file}.")
            value = node.value
        else:
            continue
        if not isinstance(value, (ast.List, ast.Tuple)) or not all(
            isinstance(item, ast.Constant) and isinstance(item.value, str) for item in value.elts
        ):
            raise RegressionError(f"__all__ in {file} must be a static list or tuple of names for API snapshots.")
        added = {item.value for item in value.elts if isinstance(item, ast.Constant) and isinstance(item.value, str)}
        names = names | added if isinstance(node, ast.AugAssign) and names is not None else added
    return names


def _module(root: Path, path: Path, name: str, local_modules: set[str]) -> Module:
    file = path.relative_to(root).as_posix()
    try:
        with tokenize.open(path) as stream:
            tree = ast.parse(stream.read(), filename=file)
    except (OSError, SyntaxError, UnicodeError) as error:
        raise RegressionError(f"Could not parse {file}: {error}") from error
    module = Module(file, _definitions(tree.body, file))
    is_package = path.name == "__init__.py"
    explicit = _static_all(tree, file)
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            prefix = name.split(".") if is_package else name.split(".")[:-1]
            prefix = prefix[: max(0, len(prefix) - node.level + 1)] if node.level else []
            if node.module:
                prefix.append(node.module)
            for alias in node.names:
                if alias.name == "*":
                    if explicit is not None or is_package:
                        raise RegressionError(f"Star imports in {file} cannot be resolved safely for API snapshots.")
                    continue
                local = alias.asname or alias.name
                target = ".".join((*prefix, alias.name))
                module.imports[local] = target
                if alias.asname == alias.name or (
                    is_package and (node.level or ".".join(prefix) in local_modules or target in local_modules)
                ):
                    module.exports.add(local)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split(".")[0]
                module.imports[local] = alias.name if alias.asname else local
                if alias.asname == alias.name or (is_package and alias.asname and alias.name in local_modules):
                    module.exports.add(local)
    module.exports = (
        explicit
        if explicit is not None
        else {item for item in (*module.exports, *module.symbols) if "." not in item and _public(item)}
    )
    return module


def _resolve(
    modules: dict[str, Module], module: str, name: str, seen: frozenset[tuple[str, str]] = frozenset()
) -> dict[str, Symbol]:
    info = modules[module]
    if (module, name) in seen:
        return {"": Symbol(info.file, "export", binding=f"{module}.{name}")}
    if name in info.symbols:
        return {
            key[len(name) :]: symbol
            for key, symbol in info.symbols.items()
            if key == name or key.startswith(f"{name}.")
        }
    target = info.imports.get(name)
    if target is None:
        raise RegressionError(f"Export {name!r} in {info.file} has no statically resolvable definition.")
    target_module, _, target_name = target.rpartition(".")
    if target in modules:
        resolved = {"": Symbol(info.file, "module", binding=target)}
        # A public child module is collected separately under its own name.
        if target == f"{module}.{name}" and all(_public(part) for part in target.split(".")):
            return resolved
        for export in sorted(modules[target].exports):
            for suffix, symbol in _resolve(modules, target, export, seen | {(module, name)}).items():
                resolved[f".{export}{suffix}"] = symbol
        return resolved
    if target_module in modules:
        return _resolve(modules, target_module, target_name, seen | {(module, name)})
    return {"": Symbol(info.file, "export", binding=target)}


def _collect_api(root: Path, paths: list[str], *, allow_missing: bool = False) -> dict[str, Symbol]:
    files = _sources(root, paths, allow_missing=allow_missing)
    local_modules = set(files)
    modules = {name: _module(root, file, name, local_modules) for name, file in files.items()}
    symbols: dict[str, Symbol] = {}
    for name, module in sorted(modules.items()):
        if any(not _public(part) for part in name.split(".")):
            continue
        symbols[name] = Symbol(module.file, "module")
        for export in sorted(module.exports):
            for suffix, symbol in _resolve(modules, name, export).items():
                symbols[f"{name}.{export}{suffix}"] = symbol
    return symbols


_PARAMETER_KINDS = {"positional-only", "positional-or-keyword", "keyword-only", "var-positional", "var-keyword"}
_SYMBOL_KINDS = {"module", "class", "function", "async-function", "attribute", "export"}


def _optional_string(value: object) -> bool:
    return value is None or isinstance(value, str)


def _decode_snapshot(data: Any) -> tuple[list[str], dict[str, Symbol]]:
    def invalid() -> RegressionError:
        return RegressionError("Invalid API snapshot. Expected a pyrepnix API snapshot with schemaVersion 1.")

    if (
        not isinstance(data, dict)
        or data.get("kind") != SNAPSHOT_KIND
        or type(data.get("schemaVersion")) is not int
        or data["schemaVersion"] != 1
    ):
        raise invalid()
    paths, entries = data.get("paths"), data.get("symbols")
    if not isinstance(paths, list) or not paths or not all(isinstance(path, str) for path in paths):
        raise invalid()
    if not isinstance(entries, dict) or not entries:
        raise invalid()
    symbols: dict[str, Symbol] = {}
    for name, raw in entries.items():
        if (
            not isinstance(raw, dict)
            or set(raw) != {"file", "kind", "parameters", "annotation", "binding"}
            or not isinstance(raw["file"], str)
            or not isinstance(raw["kind"], str)
            or raw["kind"] not in _SYMBOL_KINDS
            or not isinstance(raw["parameters"], list)
            or not _optional_string(raw["annotation"])
            or not _optional_string(raw["binding"])
        ):
            raise invalid()
        file = Path(raw["file"])
        if file.is_absolute() or ".." in file.parts or not str(file).endswith(".py"):
            raise invalid()
        params = []
        for param in raw["parameters"]:
            if (
                not isinstance(param, dict)
                or set(param) != {"name", "kind", "annotation", "default"}
                or not isinstance(param["name"], str)
                or not isinstance(param["kind"], str)
                or param["kind"] not in _PARAMETER_KINDS
                or not _optional_string(param["annotation"])
                or not _optional_string(param["default"])
            ):
                raise invalid()
            params.append(Parameter(**param))
        if len({param.name for param in params}) != len(params):
            raise invalid()
        symbols[name] = Symbol(raw["file"], raw["kind"], tuple(params), raw["annotation"], raw["binding"])
    return paths, symbols


def write_api_snapshot(root: Path, config: Config, *, overwrite: bool = False) -> Path:
    """Capture an API reference from source only; replace a valid snapshot only when explicitly allowed."""
    root = root.resolve()
    path = inside(root, config.api_baseline)
    if path.suffix.lower() != ".json" or path.is_symlink():
        raise RegressionError("API baseline must be a regular repository-relative JSON file.")
    old_bytes = None
    if path.exists():
        if not overwrite:
            raise RegressionError(
                f"API snapshot already exists at {config.api_baseline}; use --overwrite to update it."
            )
        if not path.is_file():
            raise RegressionError(f"API snapshot destination is not a regular file: {config.api_baseline}")
        try:
            old_bytes = path.read_bytes()
            _decode_snapshot(json.loads(old_bytes))
        except (OSError, ValueError, RegressionError) as error:
            raise RegressionError(f"Refusing to replace {config.api_baseline}: {error}") from error
    symbols = _collect_api(root, config.api_paths)
    if not symbols:
        raise RegressionError("No public Python modules were found in api-compatibility.paths.")
    data = {
        "kind": SNAPSHOT_KIND,
        "schemaVersion": 1,
        "paths": sorted(set(config.api_paths)),
        "symbols": {name: asdict(symbol) for name, symbol in symbols.items()},
    }
    encoded = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
    write_error = write_atomic(path, old_bytes, encoded)
    if write_error:
        raise RegressionError(write_error)
    return path


def _positional(params: tuple[Parameter, ...]) -> list[Parameter]:
    return [p for p in params if p.kind in ("positional-only", "positional-or-keyword")]


def _param_changes(old: Parameter, new: Parameter) -> list[str]:
    changes = []
    if old.kind != new.kind or (old.kind in ("positional-or-keyword", "keyword-only") and old.name != new.name):
        changes.append(f"parameter {old.name!r} changed name or kind")
    if old.default != new.default:
        changes.append(f"parameter {old.name!r} changed default")
    if old.annotation != new.annotation:
        changes.append(f"parameter {old.name!r} changed annotation")
    return changes


def _signature_changes(old: Symbol, new: Symbol) -> list[str]:
    if old.kind != new.kind or old.binding != new.binding:
        return ["symbol kind or binding changed"]
    changes = []
    if old.annotation != new.annotation:
        changes.append("annotation changed")
    old_pos, new_pos = _positional(old.parameters), _positional(new.parameters)
    for index, param in enumerate(old_pos):
        if index >= len(new_pos):
            changes.append(f"parameter {param.name!r} was removed")
        else:
            changes.extend(_param_changes(param, new_pos[index]))
    for param in new_pos[len(old_pos) :]:
        if param.default is None:
            changes.append(f"required positional parameter {param.name!r} was added")
        elif any(p.kind == "var-positional" for p in old.parameters):
            changes.append(f"positional parameter {param.name!r} now consumes variadic arguments")
    old_keywords = {p.name: p for p in old.parameters if p.kind == "keyword-only"}
    new_keywords = {p.name: p for p in new.parameters if p.kind == "keyword-only"}
    for name, param in old_keywords.items():
        if name not in new_keywords:
            changes.append(f"keyword-only parameter {name!r} was removed")
        else:
            changes.extend(_param_changes(param, new_keywords[name]))
    changes.extend(
        f"required keyword-only parameter {name!r} was added"
        for name, param in new_keywords.items()
        if name not in old_keywords and param.default is None
    )
    for kind in ("var-positional", "var-keyword"):
        before = next((p for p in old.parameters if p.kind == kind), None)
        after = next((p for p in new.parameters if p.kind == kind), None)
        if before and after:
            changes.extend(_param_changes(before, after))
        elif before:
            changes.append(f"variadic parameter {before.name!r} was removed")
    return changes


def _api_check(inp: RunInput) -> Outcome:
    config, root = inp.config, inp.ctx.root
    try:
        paths, baseline = _decode_snapshot(read_json(inside(root, config.api_baseline)))
        if sorted(set(paths)) != sorted(set(config.api_paths)):
            raise RegressionError(
                "API snapshot paths differ from api-compatibility.paths. Review and regenerate the snapshot."
            )
        current = _collect_api(root, config.api_paths, allow_missing=True)
    except RegressionError as error:
        return Outcome(error=str(error))
    findings = []
    for name, old in sorted(baseline.items()):
        updated = current.get(name)
        if updated is None:
            kind = "removed-symbol"
            message = f"Public API symbol {name} was removed."
        elif changes := _signature_changes(old, updated):
            kind = "changed-signature"
            message = f"Public API symbol {name}: {', '.join(changes)}."
        else:
            continue
        findings.append(
            Finding(
                API_ID,
                API_ID,
                kind,
                "error",
                message,
                rule_id=f"{API_ID}/{kind}",
                file=updated.file if updated else old.file,
                remediation="Restore the public API or review the breaking change and explicitly update the snapshot.",
                metadata={"symbol": name, "fingerprint": name},
            )
        )
    return Outcome(findings=findings, message=f"Compared {len(baseline)} public API symbols against the snapshot.")
