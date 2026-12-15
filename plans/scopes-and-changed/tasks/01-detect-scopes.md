# Detect workspace scopes and list them in audit

Type: task
Status: resolved
Blocked by: —
Test first: yes
Level: 2
Story: scopes
Acceptance: python -m pytest plans/scopes-and-changed/acceptance/test_story_1_see_the_workspace_scopes.py -q
Touches: src/pyrepnix/repository/scopes.py, src/pyrepnix/repository/detect.py, src/pyrepnix/audit.py, src/pyrepnix/reporting/reporters.py, tests/test_scopes.py

New module `src/pyrepnix/repository/scopes.py` (new) with:

- `@dataclass(frozen=True) class Scope: path: str; name: str; has_tests: bool` (`path` is posix, relative to the root, `.` for the root).
- `detect_scopes(root: Path, pyproject: dict[str, Any], files: list[str], test_files: list[str]) -> tuple[list[Scope], list[str]]` returning the scopes (`.` first, members sorted by path) and diagnostics.
  - With `[tool.uv.workspace]` in the root pyproject: expand each `members` glob with `root.glob(pattern)`, drop anything matched by an `exclude` glob, keep only folders that hold a `pyproject.toml`, that resolve inside `root` (`Path.resolve()` then `relative_to(root)`; anything else is skipped silently) and that are not the root itself. A `members`/`exclude` value that is not a list of strings adds a diagnostic (`[tool.uv.workspace] members must be a list of strings`) and falls back to the walk below.
  - Without it: every entry of `files` named `pyproject.toml` whose folder is 1 to 3 levels below the root and has no path part starting with `.` (`files` comes from `_walk`, which already skips `IGNORED_DIRS` and `*.egg-info`).
  - `name`: the member's `project.name` (read with `pyrepnix.repository.toml.load_toml`; a parse error or missing name falls back to the folder name). For `.`: the root pyproject's `project.name`, else `root.name`.
  - `has_tests`: some entry of `test_files` lies under the scope's folder and its owning scope (see `scope_of`) is this scope.
- `scope_of(path: str | None, scopes: list[Scope]) -> str | None`: the path of the scope whose folder is the longest prefix of `path` (`.` when none), `None` for `None`.

Add `scopes: list[Scope] = field(default_factory=list)` to `RepositoryContext` in `src/pyrepnix/repository/detect.py` and fill it in `detect_repository` (append its diagnostics to `diagnostics`). Do not run `detect_repository` per member (spec.md § Decisions).

Audit: `AuditReport.to_dict` in `src/pyrepnix/audit.py` gains a top-level `"scopes": [{"path", "name", "hasTests"}]`. `render_audit` in `src/pyrepnix/reporting/reporters.py` prints one line `Scopes: <path> (<name>), ...` right after the `Roles:` line. Nothing else in the audit output changes.

## Not in this ticket

- Using scopes in `check` (ticket 03) and scope config (ticket 02).
- Scopes in `audit --format markdown` (not in scope).

## Done when

- `tests/test_scopes.py` (new), using the `repo` fixture from `tests/conftest.py`, proves: a uv workspace with `members = ["packages/*"]` and two members gives 3 scopes in order with names from `project.name`; `exclude = ["packages/b"]` removes one; a glob matching a folder without `pyproject.toml` or `../outside` adds nothing; without a uv workspace a `pyproject.toml` at depth 1 to 3 is a member, at depth 4 and under `.hidden/`, `node_modules/`, `.venv/` is not; `has_tests` is false for a member with no tests and for `.` when every test lives in members; `scope_of` picks the longest prefix and returns `.` for root files; `audit --format json` on the fixture `repo` lists exactly `[{"path": ".", "name": "demo", "hasTests": true}]`. `python -m pytest tests/test_scopes.py -q` passes.
- `python -m pyrepnix audit --format json` on pyrepnix itself prints a `scopes` array with one entry whose path is `.`.
- All existing tests still pass: `python -m pytest -q`.

```check
$ python -m pytest tests/test_scopes.py -q
prints passed
$ python -m pyrepnix audit --format json
prints "scopes"
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 1, § Design, § Decisions (Where scope detection runs), § Interfaces
- `src/pyrepnix/repository/detect.py` (`_walk`, `IGNORED_DIRS`, `_is_test_file`, `detect_repository`), `src/pyrepnix/repository/toml.py` (`load_toml`), `src/pyrepnix/audit.py` (`AuditReport.to_dict`), `src/pyrepnix/reporting/reporters.py` (`render_audit`), `tests/conftest.py` (`Repo`, `repo`) — read-only
- map.md § Decisions so far (uv workspace docs)

## Answer

- **Built**: `src/pyrepnix/repository/scopes.py` (new: `Scope`, `detect_scopes`, `scope_of`), `detect.py` (`RepositoryContext.scopes`, filled in `detect_repository`, diagnostics appended), `audit.py` (`"scopes"` in `to_dict`), `reporters.py` (`Scopes:` line after `Roles:`), `tests/test_scopes.py` (new, 10 tests).
- **Proof**: `python -m pytest tests/test_scopes.py -q` -> 10 passed. `python -m pyrepnix audit --format json` on pyrepnix -> scopes `[{'path': '.', 'name': 'pyrepnix', 'hasTests': True}]`. `python -m pytest -q` -> 122 passed. Story 1 acceptance -> 9 passed. ruff check, ruff format --check, mypy clean. Test-first commit 8e65e5f failed at collection (module missing).
- **Decisions**: a non-dict/bad `members`/`exclude` falls back to the walk with the diagnostic; the diagnostic text is exactly as in the ticket. Members without `pyproject.toml` are dropped in workspace mode. `scope_of` is a plain prefix match on `scope.path + "/"`.
- **Shortcuts taken**: none.
- **For later tickets**: `scopes.py` does not import `detect` (cycle). `Scope.has_tests` is false for `.` when all tests live in members. The text audit always prints a `Scopes:` line, even with only `.`.
