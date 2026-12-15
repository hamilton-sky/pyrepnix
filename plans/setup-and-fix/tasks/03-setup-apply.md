# Apply the setup plan: confirm, append sections safely, run the installer

Type: task
Status: resolved
Blocked by: 02
Test first: yes
Level: 3
Story: setup
Reviewer: security
Acceptance: python -m pytest plans/setup-and-fix/acceptance/test_story_2_apply_a_setup_plan.py -q
Touches: src/pyrepnix/setup.py, src/pyrepnix/cli.py, tests/test_setup_apply.py

Add `apply_plan(ctx, config, plan)` to `src/pyrepnix/setup.py` and the `setup [--select ids] [--yes]` path in `src/pyrepnix/cli.py` (replace the "use --plan" branch from ticket 02). Order, all before any write: nothing to add → print `Nothing left to add.`, exit 0, no prompt; conflicts → exit 2; resolve the installer (`ctx.find_binary(argv[0])`, venv first then PATH; for pip only `ctx.venv_bin`'s `python`) → not found exits 2; build the new `pyproject.toml` text (validated with `repository.toml.loads_toml` from ticket 02; old bytes unchanged as prefix, a newline added if missing, a blank line, `# Added by pyrepnix setup`, the section texts), parse it and check that the old parse is unchanged apart from the added tables → otherwise exit 2. Then confirm: `sys.stdin.isatty()` and no `--yes` → print the plan, `input("Apply this plan? [y/N] ")`, only `y`/`yes` (any case) proceed, anything else or `EOFError` exits 1; not a TTY and no `--yes` → message naming `--yes`, exit 2. Then write through a temporary file in the same folder and `os.replace`, run the install argv with `runners.command.run_command` (timeout `config.timeout_seconds`), print the manual steps, and exit 0, or 2 with the installer's output (saying the sections were already added).

The input here is the user's own repository and terminal; treat a malformed `pyproject.toml`, a symlinked one, and an interrupted write as ways to lose data.

## Not in this ticket

- `--apply-plan <file>` and plan-file hashing checks (ticket 04).
- Docs (ticket 05).

## Done when

- `tests/test_setup_apply.py` (new) proves: on a TTY (fake `sys.stdin` with `isatty()` True) `n` and EOF exit 1 and leave every file byte-identical, `y` applies; off a TTY without `--yes` exits 2 with files unchanged; `--yes` appends exactly the planned sections and the old content is a byte prefix of the new file; an existing section is never duplicated; a conflict, a missing installer and an invalid append each exit 2 with `pyproject.toml` unchanged; a failing fake installer exits 2; Hatch prints the manual step and exits 0.
- `test_round_trip_leaves_nothing_to_add`: on a uv fixture (with `uv.lock`) whose fake `uv` (written inside tests/test_setup_apply.py itself, never by changing tests/conftest.py) creates executables for the packages it is given in `.venv/bin`, `setup --plan --format json` lists packages and sections, `setup --yes` exits 0, and a second `setup --plan --format json` has `"nothingToAdd": true`.
- `python -m pytest tests/test_setup_apply.py -q` passes, and so does `python -m pytest -q`.

```check
$ python -m pytest tests/test_setup_apply.py -q
prints passed
$ python -m pytest tests/test_setup_apply.py -q -k round_trip
prints 1 passed
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 2, § Edge cases, § Risks
- `src/pyrepnix/runners/command.py` (`run_command`), `src/pyrepnix/repository/detect.py` (`find_binary`, `venv_bin`), `tests/conftest.py`

## Answer

**Built**: `apply_plan(ctx, config, plan, *, yes, render)` in `src/pyrepnix/setup.py` (helpers `_resolve_installer`, `_appended_text`, `_write_atomic`); `--yes` and the apply path in `src/pyrepnix/cli.py` (`--yes` with `--plan` is a parser error); `tests/test_setup_apply.py` (19 tests, committed failing first as bf29128).
Extra file: tests/test_setup.py - `test_setup_without_plan_asks_for_plan` pinned the old "needs --plan" branch; renamed to `..._off_a_terminal_asks_for_yes`, gives the repo a fake `python` so the installer resolves, and asserts exit 2 and `--yes`.

**Proof**:
- `python -m pytest tests/test_setup_apply.py -q` -> 19 passed.
- `python -m pytest tests/test_setup_apply.py -q -k round_trip` -> 1 passed, 18 deselected.
- `python -m pytest -q` -> 84 passed (left to the conductor's gate as the whole suite; run once here anyway).
- `python -m pytest plans/setup-and-fix/acceptance/test_story_2_apply_a_setup_plan.py -q` -> 26 passed.
- `ruff check .`, `ruff format --check .`, `mypy` clean; `python -m pyrepnix check` -> healthy, 0 findings.

**Decisions**: Every check (nothing to add, conflicts, installer, symlink, read and parse, append validation) runs before the prompt, so a refusal never asks. The plan is printed before the prompt and with `--yes`. `render` is passed in by cli to avoid a setup <-> reporters import cycle. The whole appended file is parsed and compared with the old parse plus the added tables (`_appended_text`), not each section alone. The file is read and written as bytes (CRLF safe); the temp file is in the same folder, gets the old mode, is fsynced, and the old bytes are re-checked just before `os.replace`. A sections-only plan skips the installer; a packages-only plan skips the write. Manual steps (`plan.manual`, Hatch/no-venv `install_manual`) are printed on success. KeyboardInterrupt at the prompt exits 1 like EOF.

**Shortcuts taken**: none. Known limit: the changed-while-running check is a re-read, not a lock, so a write between it and `os.replace` still wins.

**For later tickets**: ticket 04 can call `apply_plan` after checking the saved plan's hashes (`plan.files`); it needs a `SetupPlan` rebuilt from JSON. Ticket 05: `--yes`, exit codes 0/1/2, and the `# Added by pyrepnix setup` marker are the user-visible behaviour.
