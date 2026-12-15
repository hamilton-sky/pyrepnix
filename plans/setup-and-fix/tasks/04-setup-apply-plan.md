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

**Review fixes**: round 1 findings 1-4, all dealt with inside `Touches:`. (1) `_write_atomic` now chmods the temp file to `0o666 & ~umask` when the target is absent. (2) `apply_plan` checks conflicts before `nothing_to_add`, so conflicts exit 2. The text plan still prints both blocks: that is in `reporters.py`, outside Touches, left for the author/spec owner. (3) `--select ","` is now an argparse error (exit 2). (4) `_appended_text` skips the leading blank line when the file is new or empty. Tests for each are at the end of `tests/test_setup_apply_plan.py` (28 tests); with the src changes stashed 3 of them fail (the mode and blank-line test, the empty select test, the conflicts test). The finding on `setup --plan --yes` (ticket 02, minor) was not acted on: kept deliberately, the spec does not forbid it.

**Proof (round 2)**: `python -m pytest tests/test_setup_apply_plan.py -q` printed `28 passed`; `python -m pytest -q` printed `112 passed`; `ruff check .`, `ruff format --check .`, `mypy` clean. Acceptance run: 104 passed, 1 failed (`test_happy_path.py::test_setup_happy_path_on_a_terminal` expects `Done.` in the apply output; it fails the same with my changes stashed, so it was already failing and is not ticket 04's).

## Review findings (round 1, checkpoint, story review of setup)

FEATURE
- tickets met: 02 (conductor ran its acceptance tests and Test command; the quality review found no unmet bullet)
1. major src/pyrepnix/setup.py `_write_atomic` (ticket 03/04, setup apply path): when pyproject.toml does not exist, the new file is created through `tempfile.mkstemp`, which makes it mode 0600, and `shutil.copymode` runs only when the file already exists. Reproduced in a scratch repo with a uv.lock and an empty a.py: `pyrepnix setup --select black --yes` created pyproject.toml as `-rw------- root`. The spec edge case "No pyproject.toml: the sections are written to a new pyproject.toml" gives the user a file with the wrong permissions, and CI and other users cannot read it. Change it to create the file with the process umask (for example chmod the temp file to 0o666 & ~umask when the target is absent), and add a test that asserts the mode of a newly created pyproject.toml. (no rule)
2. minor src/pyrepnix/setup.py `apply_plan` (ticket 03): `plan.nothing_to_add` is checked before `plan.conflicts`, so a plan with conflicts but no packages and no sections prints `Nothing left to add.` and exits 0, although the spec says a plan with conflicts exits 2. For example, a pyproject.toml that does not parse and nothing to add, or a conflict pair where the selected provider is installed and needs no section. The text plan also prints both the Conflicts block and `Nothing left to add.`. Check conflicts first, or make `nothing_to_add` false when conflicts exist. The author or the spec owner decides which. (no rule)
3. minor src/pyrepnix/cli.py (ticket 02): `--select ","` (or only blanks) gives an empty list, so the plan covers nothing and says `Nothing left to add.`, while `--select ""` falls back to the baseline. Treat an empty list after splitting as a usage error (exit 2). (no rule)
4. minor src/pyrepnix/setup.py `_appended_text` (ticket 03): the appended block starts with a blank line even when the file is new or empty, so a created pyproject.toml begins with an empty line. Skip the leading blank line when old_text is empty. (no rule)

Combined-diff checks (no further finding): loads_toml is used for all setup TOML parsing as map.md requires; a saved plan is only used for `select` and hashes and the commands come from the recomputed plan; the symlink, concurrent-change and unparseable-TOML cases refuse before any write; reporters imports setup without a cycle; no unused helpers found. In this checkout `ruff check .`, `ruff format --check .`, `mypy` and `python -m pytest -q` all pass (109 passed). Scratch repo left at /tmp/pr1; no repository file was changed.

STATUS: fail
EVIDENCE: in /tmp/pr1 (uv.lock, empty a.py, no pyproject.toml), `python -m pyrepnix setup --select black --yes` printed "Added to pyproject.toml: [tool.black]" and `ls -l pyproject.toml` printed `-rw------- 1 root root 40`; `ruff check .` printed "All checks passed!", `mypy` printed "Success: no issues found in 26 source files", `python -m pytest -q` printed "109 passed".
REVIEW: FAIL

FEATURE
- tickets met: 02
1. minor src/pyrepnix/cli.py (ticket 02): `setup --plan --yes` is rejected with an argparse error. The spec does not ask for this rule, and the Interfaces section only lists the `--format`/`--apply-plan` combinations. The rule is harmless, but keep it or drop it deliberately. (no rule)

I found no unmet Done when bullet and nothing outside scope for ticket 02 in the combined diff. The files for tickets 03 and 04 are in the same diff, but I did not review them for quality.

Ticket 02 checks:
- `loads_toml` is in `repository/toml.py`, and `setup.py` does not import `tomllib` itself.
- `build_plan` takes the `baseline` recommendations when there is no `--select`. It skips active providers and dedupes packages.
- Install argv is built per environment manager, with `install.manual` for Hatch and for pip without a virtual environment.
- Conflicts cover the pair table, an unparsable `pyproject.toml` and the inline-table case. Binary-only and project-specific providers become manual steps.
- `to_dict` matches the spec's JSON layout, and the text output prints `Nothing left to add.` when the plan is empty.
- The 20 tests in `tests/test_setup.py` cover every bullet in the ticket's Done when. These include the one asserting that the repository is unchanged after `--plan`.
- An unknown `--select` id exits 2 and lists the valid ids on stderr.
- I did not read any ticket's Answer section.
- My commands left no files behind. `git status` printed nothing.

STATUS: done
EVIDENCE: `python -m pytest tests/test_setup.py -q` printed "20 passed in 0.12s". `python -m pytest plans/setup-and-fix/acceptance/test_story_1_preview_a_setup_plan.py -q` printed "18 passed in 0.11s". `python -m pyrepnix setup --plan --format json` printed `"kind": "pyrepnix-setup-plan"` and exited 0. `python -m pyrepnix setup --plan --select nope` printed "unknown provider id(s): nope. Valid ids: ..." and exited 2.
REVIEW: PASS
