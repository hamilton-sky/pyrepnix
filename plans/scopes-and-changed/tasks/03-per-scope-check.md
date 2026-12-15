# Run pytest per scope and attribute results and findings to scopes

Type: task
Status: resolved
Blocked by: 01, 02
Test first: yes
Level: 3
Story: scopes
Touches: src/pyrepnix/check.py, src/pyrepnix/core/models.py, src/pyrepnix/providers/base.py, src/pyrepnix/providers/catalog.py, tests/test_check_scopes.py

Uses `ctx.scopes` and `scope_of` from ticket 01 and `Config.mode(category, scope)` / `Config.scope_modes` from ticket 02. "A workspace" below means `len(ctx.scopes) > 1`.

- `src/pyrepnix/core/models.py`: `HealthResult.scope: str | None = None`, written by `to_dict` as `"scope"` only when set.
- `src/pyrepnix/providers/base.py`: `RunInput.scope: str | None = None` and a `cwd` property (`ctx.root` when scope is None or `.`, else `ctx.root / scope`).
- `src/pyrepnix/providers/catalog.py`: `_exec` runs in `inp.cwd`. `_pytest` adds `--ignore=<rel>` for every other scope whose folder lies inside the run's folder (relative to that folder), and parses with `n.pytest(result.stdout, str(inp.cwd))`; when the run has a scope other than `.`, a finding file `f` becomes `<scope>/f` if `inp.ctx.has_file(f"{scope}/{f}")`, else stays as printed (spec.md § Decisions, pytest finding paths).
- `src/pyrepnix/check.py`: `Task.scope: str | None = None`. In `plan_tasks`, in a workspace the `pytest` provider becomes one task per scope with `has_tests` whose `config.mode("tests", scope)` is not `off` (task ids stay unique, e.g. `pytest@packages/a`, while `HealthResult.provider` stays `pytest`); outside a workspace nothing changes. A provider is planned when its category is not `off` for at least one scope (`config.mode(cat, s.path)` over `ctx.scopes`), which equals today's rule when there is no `scopes` config. `_execute` passes `scope=task.scope` into `RunInput` and onto the `HealthResult`.
- Attribution, in `_execute` after the run and before the baseline comparison in `run_check`: in a workspace, every finding gets `scope = task.scope` for a per-scope task, else `scope_of(finding.file, ctx.scopes)` when it has a file. `Finding.fingerprint` and `id` are computed in `__post_init__`, so recompute both after setting the scope (clear them and call `__post_init__()`, or add a small helper on `Finding`). Then drop findings whose `config.mode(finding.category, finding.scope) == "off"`.
- Scoped `required`: for each scope path and category set `required` in `config.scope_modes` (and selected by `only`), append `"<category>@<path>"` to `missing` when the category has no active provider, or when it is `tests` in a workspace and that scope has no pytest task. Repo-wide `missing` entries stay plain category ids.

Level 3: this is the code behind `pyrepnix check`, the project's gate, and its exit code; a wrong planning rule silently skips gate categories. Without a workspace and without `scopes` config, `plan_tasks` and `run_check` must plan and report exactly what they did before.

## Not in this ticket

- Showing scopes in text, SARIF, GitHub and Markdown, and rendering `<category>@<scope>` missing entries (ticket 04). JSON already carries them through `to_dict`.
- `--changed` and changed-file targets (ticket 06).
- Running any provider other than pytest per scope (not in scope).

## Done when

- `tests/test_check_scopes.py` (new), on a uv workspace fixture built with the `Repo` helper (two members, each with a test file, fake `pytest`/`ruff` in `.venv/bin` that log their argv and cwd to a file), proves: pytest runs once per scope with tests, each in its folder, the root run passing `--ignore=packages/a --ignore=packages/b`; a member's failing test gives a finding with `scope` `packages/a` and file `packages/a/tests/test_a.py`; a ruff finding in `packages/b/...` gets scope `packages/b` and one in `src/...` gets `.`; fingerprints differ from the same finding without scope; `tests = "off"` in a scope removes that scope's pytest task and its findings; `tests = "required"` on a scope without tests exits 2 with `tests@packages/x` in `summary.missingRequired`; a repo-wide `lint = "off"` with a scope set to `optional` runs ruff and keeps only that scope's findings. `python -m pytest tests/test_check_scopes.py -q` passes.
- On the single-package `repo` fixture, `check --format json` has no `scope` key anywhere and the same results as before (the existing `tests/test_cli.py` and `tests/test_outputs.py` pass unchanged).
- All existing tests still pass: `python -m pytest -q`.

```check
$ python -m pytest tests/test_check_scopes.py -q
prints passed
$ python -m pytest tests/test_cli.py tests/test_outputs.py -q
prints passed
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 2, § Story 3, § Design, § Decisions, § Interfaces
- map.md § Decisions so far (pytest `--ignore` resolves paths against the working directory)
- `src/pyrepnix/check.py` (`Task`, `plan_tasks`, `_execute`, `run_check`), `src/pyrepnix/providers/catalog.py` (`_exec`, `_pytest`), `src/pyrepnix/providers/normalizers.py` (`_rel`, `pytest`) — read-only, `src/pyrepnix/core/models.py` (`Finding.__post_init__`)
- `tests/test_fix.py` has an argv-logging fake tool pattern to copy (do not change `tests/conftest.py`)

## Answer

**Built**: `src/pyrepnix/core/models.py` (`HealthResult.scope`, emitted by `to_dict` only when set; `Finding.with_scope` clears and recomputes fingerprint and id), `providers/base.py` (`RunInput.scope`, `cwd`), `providers/catalog.py` (`_exec` uses `inp.cwd`; `_pytest` adds `--ignore=<rel>` for nested scopes, parses in `inp.cwd`, prefixes finding files with the scope when the file exists), `check.py` (`Task.scope`; per-scope pytest tasks `pytest@<path>` in a workspace; provider planned when not off in at least one scope; attribution and off-filter in `_execute`; scoped `required` entries `<cat>@<path>` in `missing`; temp dir name sanitised), `tests/test_check_scopes.py` (new, 8 tests). The failing-test commit had one over-long line; the build commit reformats it (test content unchanged).

**Proof**:
- `python -m pytest tests/test_check_scopes.py -q` printed `8 passed`.
- `python -m pytest tests/test_cli.py tests/test_outputs.py -q` (with test_fix.py) printed `30 passed`; `test_single_package_has_no_scope_key` proves no `scope` in single-package JSON.
- `python -m pytest -q` printed `134 passed`. Also `ruff check .`, `ruff format --check .`, `mypy` clean, and `pyrepnix check` printed `healthy — 0 findings`.

**Decisions**: Root scope pytest task id is `pytest@.`; `HealthResult.provider` stays `pytest`. Attribution and the `off` filter run only in a workspace (`len(ctx.scopes) > 1`), so single-package output is unchanged. A finding with no file and no per-scope task gets no scope. A finding attributed to `.` fingerprints the same as an unscoped one (`scope or "."`). Scoped `required` is judged against repo-wide covered categories (any active provider or custom check), plus the per-scope pytest task for `tests` in a workspace. Custom checks still use the repo-wide mode.

**Shortcuts taken**: none known. Limits: `pyrepnix fix` still gates fixers on repo-wide mode only; a workspace with no scope having tests plans no pytest task (formerly one run that warned).

**For later tickets**: ticket 04 renders `scope` and `<category>@<scope>` missing entries; JSON already carries them. Ticket 06 builds on `RunInput.scope`/`cwd` and `Task.scope`; per-scope task ids contain `/` and `@`.

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
suppress: src/pyrepnix/check.py: status,  # type: ignore[arg-type]
if a finding is intended, the ticket needs a line like: Floor: allow <category>

## Review fixes

Floor guard (`# type: ignore[arg-type]` on `status` in `check.py`): the reformatted `HealthResult(...)` call moved the pre-existing ignore onto a new line. Fixed without any suppression: `status` is now annotated `Status` (imported from `core.models`), so the ignore is gone. `ruff check`, `ruff format --check`, `mypy` clean; `python -m pytest -q` printed `134 passed`; `tests/test_check_scopes.py tests/test_cli.py tests/test_outputs.py` printed `27 passed`; `pyrepnix check` printed `healthy — 0 findings`.
