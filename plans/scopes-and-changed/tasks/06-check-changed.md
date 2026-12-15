# Add `check --changed [BASE]`: narrow file-level providers and per-scope pytest

Type: task
Status: resolved
Blocked by: 03, 04, 05
Test first: yes
Level: 3
Story: changed
Acceptance: python -m pytest plans/scopes-and-changed/acceptance/test_story_4_check_only_what_changed.py -q
Touches: src/pyrepnix/check.py, src/pyrepnix/providers/base.py, src/pyrepnix/providers/catalog.py, src/pyrepnix/cli.py, tests/test_check_changed.py

Uses `changed_files`/`ChangedFilesError` from ticket 05, the per-scope pytest tasks and `RunInput.scope` from ticket 03, and the `skipped` message display from ticket 04.

- `src/pyrepnix/providers/base.py`: `Provider.file_types: tuple[str, ...] | None = None` (None: whole-program; a tuple of suffixes; `("*",)`: any file) and `RunInput.paths: list[str] | None = None`.
- `src/pyrepnix/providers/catalog.py`: when `inp.paths` is set, the file-level providers use it in place of their folder targets: `ruff` → `check --output-format json --no-fix --exit-zero --force-exclude <paths>`; `ruff-format` → `format --check --force-exclude <paths>`; `black` → `--check <paths>`; `isort` → `--check-only --filter-files <paths>`; `bandit` → its config args, `<paths>`, `-f json -q` (no `-r`); `codespell` → `<paths>`. Set `file_types` to `(".py", ".pyi")` on ruff, ruff-format, black and isort, `(".py",)` on bandit and `("*",)` on codespell; no other provider gets `file_types`. Without `paths` every command stays exactly as today. A small extension of `simple` (for example an optional `changed_args(ctx, paths)` callable) is fine; keep the existing `args(ctx)` lambdas.
- `src/pyrepnix/check.py`: `ROOT_CONFIG_FILES` (the eleven names in spec.md § Story 4). `run_check(..., changed: Collection[str] | None = None)` passes it to `plan_tasks`. With `changed` set and no root config file changed: keep the paths where `ctx.has_file(path)`; a task whose provider has `file_types` gets `Task.paths` = the kept paths matching its suffixes (bandit: also in `ctx.source_files`), sorted, or, when none match, `Task.skip = "no changed file matches <provider name>"`, which `_execute` turns into a `skipped` `HealthResult` without running anything (an `unavailable` error still wins). When any changed path (kept or deleted) is in `ROOT_CONFIG_FILES`, the run is a root config run: every scope is affected and the file-level tasks get no `paths` and no `skip`, so they run on `.` exactly as without `--changed` (brief, Decided). Otherwise the affected scopes are `.` plus `scope_of(path)` of each changed path; per-scope pytest tasks outside the affected scopes are not planned. A skipped provider still counts as covering its categories. Whole-program providers and the baseline logic are untouched. `_execute` passes `paths=task.paths` into `RunInput`.
- `src/pyrepnix/cli.py`: `check --changed [BASE]` (`nargs="?"`, `const=""`, default None; an empty BASE means no base). Reject `--changed` with `--write-baseline` or `--prune-baseline` through `parser.error` (exit 2; brief, Decided). Call `changed_files(root, base or None, float(config.timeout_seconds))` after the `is_python` check; on `ChangedFilesError` print `pyrepnix: <message>` to stderr and return 2. Pass the list to `run_check`.

Level 3: it changes what the gate runs and reaches git with user input (through ticket 05's checks), and a partial run must never rewrite the baseline.

## Not in this ticket

- `fix --changed` and selecting pytest tests by changed files (not in scope).
- README and CHANGELOG (ticket 07).

## Done when

- `tests/test_check_changed.py` (new) builds a git repository in `tmp_path` with the `Repo` helper (commit everything, `.venv/` in `.gitignore`; skip the module when `shutil.which("git")` is None) and argv-logging fake tools, and proves: on the single-package fixture an edit to `src/demo/__init__.py` gives ruff, ruff-format and codespell commands naming only that file (ruff with `--force-exclude`), a changed `README.md` alone makes ruff `skipped` with its message in JSON and text, bandit gets no test file, and a deleted file is passed to nothing; without `--changed` every command is unchanged; `--changed` with `--write-baseline` and with `--prune-baseline` exits 2; `--changed -x`, `--changed=nope` and a non-git folder exit 2 with `pyrepnix:` on stderr; a changed root `ruff.toml` in a workspace runs pytest in every scope and runs ruff, ruff-format and codespell on `.` with the same argv as without `--changed`.
- The bar test `test_bar_workspace_changed_one_member` in the same file: on a uv workspace fixture with members `packages/a` and `packages/b`, `audit --format json` lists 3 scopes; after committing and then editing the fixture's member module (new in the tmp fixture: packages/a/src/a/core.py), `check --changed --format json` exits 0, its `ruff` result's `command` ends with that one path and names no other file, and its `pytest` results have scopes `.` (only when the root has tests) and `packages/a`, none with `packages/b`. `python -m pytest tests/test_check_changed.py -q -k bar` prints `1 passed`.
- `python -m pyrepnix check --help` lists `--changed`.
- All existing tests still pass: `python -m pytest -q`.

```check
$ python -m pytest tests/test_check_changed.py -q
prints passed
needs git on the PATH
$ python -m pytest tests/test_check_changed.py -q -k bar
prints 1 passed
needs git on the PATH
$ python -m pyrepnix check --help
prints --changed
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 4, § Edge cases, § Decisions (Root config change, `--changed` with baseline writing, Explicit files and tool excludes), § Interfaces
- map.md § Decisions so far (Ruff, isort, Black, Bandit and codespell explicit-file handling)
- `src/pyrepnix/check.py` (`plan_tasks`, `_execute`, `run_check`), `src/pyrepnix/providers/catalog.py` (`simple`, `_bandit_args`, the six provider entries), `src/pyrepnix/cli.py` (`build_parser`, `main`), `src/pyrepnix/repository/changes.py` (new, from ticket 05)

## Answer

**Built**: `src/pyrepnix/providers/base.py` (`Provider.file_types`, `RunInput.paths`), `src/pyrepnix/providers/catalog.py` (`simple(changed_args=...)`, `_bandit_changed_args`, `file_types` and changed args on ruff, ruff-format, black, isort, bandit, codespell), `src/pyrepnix/check.py` (`ROOT_CONFIG_FILES`, `Task.paths`/`Task.skip`, `plan_tasks(changed=)`, `run_check(changed=)`, skipped result in `_execute` after the unavailable check), `src/pyrepnix/cli.py` (`--changed [BASE]`, usage error with the baseline flags, `changed_files` call after the `is_python` check), `tests/test_check_changed.py` (11 tests, committed first as `b12ea18`).

**Proof**:
- `python -m pytest tests/test_check_changed.py -q` printed `11 passed`.
- `python -m pytest tests/test_check_changed.py -q -k bar` printed `1 passed, 10 deselected`.
- `python -m pyrepnix check --help` lists `--changed [BASE]`.
- `python -m pytest -q` printed `158 passed`. `ruff check .`, `ruff format --check .`, `mypy` clean; `pyrepnix check` prints `healthy - 0 findings`.
- Acceptance run (not mine to change): `python -m pytest plans/scopes-and-changed/acceptance -q` gives 77 passed, 3 failed; all Story 4 tests pass except `test_fresh_repository_without_a_commit` (see below). The other two failures are Story 2/edge-case tests outside this ticket.

**Decisions**:
- Bandit changed args are `[-c pyproject.toml] -f json -q <paths>` (paths last), not paths before `-f`: the acceptance test reads `command[-1]` as the file, and bandit does not care about order.
- Required-tests `missing` check uses every scope with tests (collected before the affected filter), so unaffected scopes are not reported missing.
- Bandit also needs the path in `ctx.source_files` (so no test files); kept as `provider.id == "bandit"` in `_changed_paths`.
- When the paths list is empty the task gets `skip` and no `paths`.

**Shortcuts taken**: none.

**For later tickets**: acceptance `test_fresh_repository_without_a_commit` stages `pyproject.toml`, which makes it a root config change (spec Story 4 and the brief's Decided line), so ruff runs on `.` and the test expects the three files; the test and the spec disagree, the tester should relax it (like 02 and 04). Ticket 07 documents the flag; `--changed lint` reads `lint` as BASE.

**Review fixes**: the one finding (acceptance `test_fresh_repository_without_a_commit`) was put to the po (`## Consulted (po)`): the test is wrong, since a staged or untracked `pyproject.toml` is a changed root config file and ruff must get `.`. The po ruled to keep the code and leave the test failing; the tester relaxes it. No code changed. Re-run: Story 4 acceptance file gives 35 passed, 1 failed (that test only); tests/test_check_changed.py 11 passed; `-k bar` 1 passed; full `python -m pytest -q` 158 passed; ruff and mypy clean.

## Review findings (round 1, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python -m pytest plans/scopes-and-changed/acceptance/test_story_4_check_only_what_changed.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

..................................F.                                     [100%]
=================================== FAILURES ===================================
____________________ test_fresh_repository_without_a_commit ____________________

single = <helpers.Repo object at 0x7f48ddad29f0>
capsys = <_pytest.capture.CaptureFixture object at 0x7f48ddb4dd50>

    def test_fresh_repository_without_a_commit(single, capsys) -> None:
        single.git_init(commit=False)
        single.git("add", "pyproject.toml", "src/solo/core.py")  # staged; the rest stays untracked
        code, report = changed_run(single, capsys)
        assert code == 0
        [check] = tool_calls(single, "ruff", "check")
>       assert sorted(file_args(check)) == ["src/solo/__init__.py", "src/solo/core.py", "tests/test_solo.py"]
E       AssertionError: assert ['.'] == ['src/solo/__...test_solo.py']
E         
E         At index 0 diff: '.' != 'src/solo/__init__.py'
E         Right contains 2 more items, first extra item: 'src/solo/core.py'
E         Use -v to get more diff

plans/scopes-and-changed/acceptance/test_story_4_check_only_what_changed.py:366: AssertionError
=========================== short test summary info ============================
FAILED plans/scopes-and-changed/acceptance/test_story_4_check_only_what_changed.py::test_fresh_repository_without_a_commit
1 failed, 35 passed in 5.33s

## Ask: po

The acceptance test `test_fresh_repository_without_a_commit` (plans/scopes-and-changed/acceptance/test_story_4_check_only_what_changed.py, line ~362) stages `pyproject.toml` and `src/solo/core.py` and expects ruff to get exactly `src/solo/__init__.py`, `src/solo/core.py` and `tests/test_solo.py`. spec.md Story 4 (line 52) and the Decisions entry "Root config change and file-level providers" say that when a root config file such as `pyproject.toml` changed, the file-level providers run on `.` exactly as without `--changed`. A staged `pyproject.toml` is a changed root config file, so ruff correctly gets `.` and the test cannot pass without breaking the spec.

What I checked: ran the Story 4 acceptance file (35 passed, 1 failed, only this test); the implementation follows spec line 52 and the brief's Decided line. All other Story 4 tests pass.

Options: (a) the tester changes the test to stage a non-config file (for example only `src/solo/core.py`) so the three-file expectation holds; (b) the po changes the spec so a config change in a fresh repository narrows the run (contradicts the brief's Decided line). Recommend (a).

## Consulted (po)

**Question:**

The acceptance test `test_fresh_repository_without_a_commit` (plans/scopes-and-changed/acceptance/test_story_4_check_only_what_changed.py, line ~362) stages `pyproject.toml` and `src/solo/core.py` and expects ruff to get exactly `src/solo/__init__.py`, `src/solo/core.py` and `tests/test_solo.py`. spec.md Story 4 (line 52) and the Decisions entry "Root config change and file-level providers" say that when a root config file such as `pyproject.toml` changed, the file-level providers run on `.` exactly as without `--changed`. A staged `pyproject.toml` is a changed root config file, so ruff correctly gets `.` and the test cannot pass without breaking the spec.

What I checked: ran the Story 4 acceptance file (35 passed, 1 failed, only this test); the implementation follows spec line 52 and the brief's Decided line. All other Story 4 tests pass.

Options: (a) the tester changes the test to stage a non-config file (for example only `src/solo/core.py`) so the three-file expectation holds; (b) the po changes the spec so a config change in a fresh repository narrows the run (contradicts the brief's Decided line). Recommend (a).

**Answer:**

The test is wrong. In this scenario a root config file is changed, so ruff must get `.`. Keep the code as built and do not change spec.md. Option (a) as proposed (stage only `src/solo/core.py`) is not enough. In a fresh repository with no commit, every file not staged is untracked, and spec.md counts untracked files as changed. An untracked `pyproject.toml` is therefore still a changed root config file. The tester should rewrite the test in one of two ways:
- Keep the fixture and assert that ruff gets `.` (no file arguments) because `pyproject.toml` is changed. This still checks that staged and untracked files are seen in a fresh repository.
- Or, to keep the three-file expectation, make sure no root config file is changed. For example, `.gitignore` the config file in that fixture, if the `single` fixture can run without it being read by git. Otherwise use the first way.
Keep the `HEAD` exit-2 half of the test as it is.

The product owner ruled the test wrong: leave it failing and finish the rest. The tester changes it once this ticket is resolved.

## Review findings (round 2, pair review)

Reviewed 97fc4df8db03..5e7050f67e18 (END = the ticket's last commit, which is HEAD). I did not read the Answer.

QUALITY
1. major src/pyrepnix/providers/catalog.py (all `changed_args`, plus `_bandit_changed_args`; paths built in src/pyrepnix/check.py `_changed_paths`): changed paths go onto the tool command line with no `--` and no `./` prefix. `changed_files` takes names from git and `has_file` only checks that the name is in the repo file list. A contributor can add a file whose name starts with `-`, for example `-w` or `--write-changes`, which codespell (suffix `*`) reads as an option, or `--config=x.py`, which ruff, black and isort read as an option. Hostile-caller probe of the changed-path input: `check --changed` on an untrusted branch can then turn a read-only check into a file-writing run, change which config is used, or fail the run. Probed inputs: changed path names (all six providers), BASE, `--changed` with the baseline flags, root-config detection. To fix, in `_changed_paths` or in each `changed_args` prefix any path starting with `-` with `./`, or put `--` before the paths where the tool supports it (ruff, black, isort, bandit and codespell all do). Add a test with an untracked file named `-w.py` or `--version.py`. (no rule: general correctness; the ticket is level 3)
2. minor src/pyrepnix/check.py `plan_tasks`: `plan_tasks` now runs two separate `changed is not None` checks, and `affected` and `kept` are computed even when `root_run` is true. This works but is harder to read than one `if changed is not None and not root_run:` block that builds both. (no rule)

Checked and fine: BASE option injection is guarded in `changes.py` (ticket 05). `--changed` with the baseline flags is rejected through `parser.error`, so exit 2. `ChangedFilesError` prints `pyrepnix:` and returns 2. A skipped task still counts as covering its categories. `scoped_tests` is now collected before the affected-scope filter, so required-scope logic is unchanged. Without `--changed` every command is identical. The conductor already ran the Quick failure (b12ea18, before the code), the 4 Done when checks, and `pyrepnix check`, and all passed. The acceptance test `test_fresh_repository_without_a_commit` is covered by the product owner ruling, so I did not judge it here.

STATUS: fail
EVIDENCE: git diff 97fc4df8db03..5e7050f67e18 -- src; grep -n 'startswith("-")' tests/test_check_changed.py src/pyrepnix/check.py src/pyrepnix/providers/catalog.py printed nothing, so no guard exists for dash-leading changed paths. `changes.py` only guards BASE.
REVIEW: FAIL

SPEC
- tests/test_check_changed.py proves the listed behaviours: MET. `python -m pytest tests/test_check_changed.py -q` printed `11 passed`. The file covers the single edit giving ruff, ruff-format, codespell and bandit only the changed file (with `--force-exclude` on ruff); README alone making ruff `skipped`, with the message in JSON and text; bandit getting no test file; a deleted file passed to nothing; unchanged commands without `--changed`; exit 2 for `--changed` with `--write-baseline` and `--prune-baseline`; exit 2 for `-x`, `=nope` and a non-git folder; a changed root `ruff.toml` in a workspace running pytest in every scope and ruff on `.`.
- Bar test `test_bar_workspace_changed_one_member`: MET. `-k bar` printed `1 passed, 10 deselected`.
- `python -m pyrepnix check --help` lists `--changed`: MET.
- All existing tests still pass: MET (conductor). `python -m pytest -q` printed `158 passed`.
- The acceptance file's one failure, `test_fresh_repository_without_a_commit`, is covered by the product owner ruling (test wrong).
- scope: OK. Range 97fc4df..5e7050f; changed files check.py, cli.py, providers/base.py, providers/catalog.py, tests/test_check_changed.py, plus plan notes and the ticket.
- test first: OK. b12ea18 adds the failing test before the code.
- Spec details checked in the diff: ROOT_CONFIG_FILES has eleven names; file_types set as specified; changed_args argv matches; root config change gives no paths and no skip; `_execute` returns `skipped` after `unavailable`; affected scopes are `.` plus scope_of each changed path; cli `--changed` nargs="?" const=""; parser.error with baseline flags; ChangedFilesError prints `pyrepnix: <msg>` and returns 2.

STATUS: done
EVIDENCE: `python -m pytest tests/test_check_changed.py -q` printed `11 passed`; `-k bar` printed `1 passed, 10 deselected`; `python -m pytest -q` printed `158 passed`; `python -m pyrepnix check --help | grep -- --changed` printed `[--changed [BASE]]`.
REVIEW: PASS

## Answer (round 3)

**Built**: `src/pyrepnix/check.py` (`_changed_paths` prefixes `./` to any changed path starting with `-`; `plan_tasks` computes `narrow`, `kept` and `affected` in one block), `tests/test_check_changed.py` (new `test_dash_leading_file_names_are_not_read_as_options`, committed first and seen failing).

**Proof**:
- `python -m pytest tests/test_check_changed.py -q` printed `12 passed`; `-k bar` printed `1 passed, 11 deselected`.
- `python -m pyrepnix check --help` lists `--changed [BASE]`.
- `python -m pytest -q` printed `159 passed`; `ruff check .`, `ruff format --check .`, `mypy` clean; `pyrepnix check` printed `healthy - 0 findings`.
- Story 4 acceptance: 35 passed, 1 failed (`test_fresh_repository_without_a_commit`, ruled wrong by the po).

**Decisions**: `./` prefix rather than `--` so one change covers all six providers and bandit's argument order; ruff `--force-exclude` still matches `./x`.

**Shortcuts taken**: none.

**Review fixes**: finding 1 (major): dash-leading names now get `./`, test with `-w.py` and `--version.py` across ruff check, ruff format, black, isort, codespell. Finding 2 (minor): `plan_tasks` now has one `if changed is not None and narrow:` block for `kept` and `affected`.

**For later tickets**: none.
