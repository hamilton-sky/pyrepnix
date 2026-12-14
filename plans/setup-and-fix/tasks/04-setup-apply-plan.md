# Add `setup --apply-plan <file>`: revalidate a saved plan before applying it

Type: task
Status: resolved
Blocked by: 03
Test first: yes
Level: 3
Story: setup
Reviewer: security
Acceptance: python -m pytest plans/setup-and-fix/acceptance/test_story_3_apply_a_saved_plan.py -q
Touches: src/pyrepnix/setup.py, src/pyrepnix/cli.py, tests/test_setup_apply_plan.py

Add `--apply-plan FILE` to the `setup` subparser in `src/pyrepnix/cli.py` (mutually exclusive with `--plan` and `--select`; `--format` only with `--plan`) and a loader in `src/pyrepnix/setup.py` (new in ticket 02). The file is untrusted. Read it as JSON; it must be an object with `kind == "pyrepnix-setup-plan"`, `schemaVersion == 1`, `root` equal to the current resolved root, `files` a mapping of the expected names, and `select` null or a list of strings; anything else exits 2. Recompute the SHA-256 of every file it lists: any difference (including a file now present or missing) names the file and exits 2. Recompute the plan with `build_plan(ctx, config, select)` and require its `to_dict()` to equal the saved one; otherwise exit 2 saying the repository changed. Then go through the same confirmation and apply path as `setup` (ticket 03) with the recomputed plan. Never run an argv or write a section text read from the file.

## Not in this ticket

- A signed or encrypted plan format; equality with the recomputed plan is the protection.
- Docs (ticket 05).

## Done when

- `tests/test_setup_apply_plan.py` (new) proves: a plan saved with `setup --plan --format json` applies with `--apply-plan FILE --yes` and exits 0; editing `pyproject.toml` after saving exits 2 naming it, files unchanged; a missing file, invalid JSON, wrong `kind`, wrong `schemaVersion` and another `root` each exit 2; a plan whose `install.argv` was edited to another command exits 2 and the fake command never runs; off a TTY without `--yes` exits 2; `--apply-plan` with `--plan` is an argparse error (exit 2).
- `python -m pytest tests/test_setup_apply_plan.py -q` passes, and so does `python -m pytest -q`.

```check
$ python -m pytest tests/test_setup_apply_plan.py -q
prints passed
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 3, § Decisions (Saved plans are not trusted, Files hashed)

## Answer

**Built**: `load_saved_plan(ctx, config, path)` in `src/pyrepnix/setup.py` (new, not in ticket 02); `--apply-plan FILE` in `src/pyrepnix/cli.py`; `tests/test_setup_apply_plan.py` (25 tests).

**Proof**: `python -m pytest tests/test_setup_apply_plan.py -q` printed `25 passed`. `python -m pytest -q` printed `109 passed`. Acceptance `test_story_3_apply_a_saved_plan.py` printed `17 passed`. `ruff check .`, `ruff format --check .` and `mypy` are clean. The test-only commit failed 22 of 25 before the code existed.

**Decisions**: The file is read only for validation and `select`. The plan applied is the one recomputed by `build_plan`, so no argv or section text from the file is ever used. `files` keys are limited to `pyproject.toml` and ENV_FILES before hashing, so a key like `../x` cannot read outside the root. The hash check runs over every allowed name, so a file that appeared or vanished is named. `select` must be null or a list of strings (TypeError avoided). `--apply-plan` with `--plan` or `--select` is a parser error, `--format` without `--plan` stays one. A loader error exits 2 through the existing SetupError path.

**Shortcuts taken**: none.

**For later tickets**: ticket 05 should document `--apply-plan` (README still lists it under Roadmap) and that a plan is only valid while the repository is unchanged.
