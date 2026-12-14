# Apply the setup plan: confirm, append sections safely, run the installer

Type: task
Status: open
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

