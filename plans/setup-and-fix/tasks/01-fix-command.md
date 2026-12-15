# Add `pyrepnix fix`: run active fixers, then re-check the fixed categories

Type: task
Status: resolved
Blocked by: —
Test first: yes
Level: 3
Reviewer: security
Acceptance: python -m pytest plans/setup-and-fix/acceptance/test_story_4_fix_and_re_check.py -q
Touches: src/pyrepnix/providers/base.py, src/pyrepnix/providers/catalog.py, src/pyrepnix/check.py, src/pyrepnix/fix.py, src/pyrepnix/cli.py, tests/test_fix.py

Give `Provider` (frozen dataclass in `src/pyrepnix/providers/base.py`) two optional fields: `fixer: tuple[str, ...] = ()` (arguments appended to the provider's resolved command) and `fixer_ok: tuple[int, ...] = (0,)` (exit codes that mean the fixer ran). Set them in `PROVIDERS` in `src/pyrepnix/providers/catalog.py`: `ruff` → `("check", "--fix", ".")`, ok `(0, 1)`; `ruff-format` → `("format", ".")`; `black` → `(".",)`; `isort` → `(".",)`; `codespell` → `("-w",)`, ok `(0, 65)`. The accepted codes come from the tools' own docs and source (map.md § Decisions so far): Ruff check exits 1 when violations remain after fixing; codespell exits 65 (`EX_DATAERR`) only for misspellings it could not fix, and never uses 1, so a codespell exit 1 (an uncaught Python error) is a fixer failure here. `finding_codes=(1, 65)` on codespell's check in `catalog.py` is left unchanged: it is the check path, not the fixer.

Let `plan_tasks` and `run_check` in `src/pyrepnix/check.py` accept `only: str | Collection[str] | None`; a string still means one category. Keep the existing behaviour for every current caller.

New `src/pyrepnix/fix.py` with `run_fix(ctx, config, category, check)`: choose providers whose `detect(...)` is active, that are not disabled, whose category mode is not `off`, that have a fixer and (when `category` is given) cover it; run them one at a time in `FIX_ORDER = ("ruff", "isort", "ruff-format", "black", "codespell")` via `resolve_command` + `runners.command.run_command` with `config.timeout_seconds`; then, unless `check` is false, `run_check(ctx, config, only=<categories of the fixers that ran>)`. Wire `fix [category] [--no-check]` into `build_parser`/`main` in `src/pyrepnix/cli.py` (category choices `CATEGORY_IDS`, non-Python directory exits 2 like `check`), print one line per fixer, then the check report with `reporters.render_check`. Exit codes and messages: spec.md § Story 4.

Level 3 because it changes `plan_tasks`/`run_check`, the code behind `pyrepnix check` (the project's gate): a wrong `only` set would silently skip gate categories, so every existing caller must keep running every category it ran before. It also adds a command that rewrites the user's files in place (`ruff check --fix`, formatters, `codespell -w`): `fix` runs only the fixers of active, enabled providers, never invents targets beyond `.` (codespell: none, as in its check), and never runs a fixer when the directory is not a Python project.

## Not in this ticket

- `pyrepnix setup` (tickets 02 to 04).
- README and CHANGELOG lines for `fix` (ticket 05).
- Fixers for any provider beyond the five named.

## Done when

- `tests/test_fix.py` (new), using the `repo` fixture with fake tools, proves: fixers run in `FIX_ORDER` with the right arguments (a fake tool can append its argv to a log file; write such fakes inside tests/test_fix.py itself, never by changing tests/conftest.py); `fix lint` runs only the Ruff fixer; inactive providers are not run; `--no-check` exits 0; a fixer exiting outside `fixer_ok` exits 2; `fix types` prints `Nothing to fix.` and exits 0; a fake codespell exiting 65 is accepted and one exiting 1 exits 2; `run_check` with `only=None` and with a single category string runs the same providers as before (the existing check tests still pass unchanged); the exit code equals check's exit code otherwise. `python -m pytest tests/test_fix.py -q` passes.
- `python -m pyrepnix fix --help` lists `--no-check`.
- All existing tests still pass: `python -m pytest -q`.

```check
$ python -m pytest tests/test_fix.py -q
prints passed
$ python -m pyrepnix fix --help
prints --no-check
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 4, § Design, § Decisions (Fixer order, Re-check scope)
- `src/pyrepnix/check.py` (`plan_tasks`, `run_check`), `src/pyrepnix/providers/base.py` (`resolve_command`), `tests/conftest.py` (`Repo.tool`)

## Answer

**Built**: `Provider.fixer`/`fixer_ok` (base.py) set on ruff, ruff-format, black, isort, codespell (catalog.py); `plan_tasks`/`run_check` take `str | Collection[str] | None` (check.py); new `src/pyrepnix/fix.py` (`run_fix`, `FIX_ORDER`); `fix [category] [--no-check]` in cli.py; `tests/test_fix.py` (11 tests, own argv-logging fakes). Test-only commit 8e8e8ad came first and failed (`invalid choice: 'fix'`).

**Proof**:
- `python -m pytest tests/test_fix.py -q` printed `11 passed`.
- `python -m pyrepnix fix --help` printed `--no-check  skip the re-check after fixing`.
- `python -m pytest -q` printed `45 passed`.
- Also: acceptance story 4 `24 passed`; `ruff check .`, `ruff format --check .`, `mypy` clean; `python -m pyrepnix check` healthy.

**Decisions**: `only` is normalised once to a frozenset; `None` means all, an empty collection selects nothing (so an empty set never silently runs everything). `fix` runs the re-check only when at least one fixer ran; no fixer (or none for the category) prints `Nothing to fix.` and exits 0. A fixer that does not resolve, cannot start, times out or exits outside `fixer_ok` is printed as a `FAIL` line, the remaining fixers and the re-check still run, and the exit code is 2. The re-check scope is the set of categories of the fixers that ran.

**Shortcuts taken**: none.

**For later tickets**: `run_fix` lives in `src/pyrepnix/fix.py` and the CLI prints `ok`/`FAIL` lines before the check report. README/CHANGELOG still lack `fix` (ticket 05). In `tests/test_fix.py`, `fake()` writes an argv-logging tool; the `repo` fixture counts a binary in `.venv/bin` as installed, so to make a provider inactive remove both its declaration and its tool section.
