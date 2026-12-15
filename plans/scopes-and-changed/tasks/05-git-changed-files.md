# Read the changed files from git safely

Type: task
Status: resolved
Blocked by: —
Test first: yes
Level: 3
Story: changed
Reviewer: security
Touches: src/pyrepnix/repository/changes.py, tests/test_changes.py

New module `src/pyrepnix/repository/changes.py` (new) with `class ChangedFilesError(Exception)` and `changed_files(root: Path, base: str | None = None, timeout: float = 60) -> list[str]`. Every git call goes through `pyrepnix.runners.command.run_command` with `cwd=root` (an argv list, never a shell). Steps:

1. `base` that starts with `-` → `ChangedFilesError("BASE must be a git commit, not an option: '<base>'")` before running anything.
2. `git rev-parse --is-inside-work-tree`; a spawn error → `ChangedFilesError("--changed needs git, which could not be started: ...")`; a non-zero exit or output other than `true` → `ChangedFilesError("--changed needs a git work tree; <root> is not inside one")`.
3. With `base`: `git rev-parse --verify --quiet <base>^{commit}`; non-zero → `ChangedFilesError("'<base>' is not a valid git commit")`.
4. Collect, each with `-z` and split on NUL: `git diff --name-only -z --relative` (unstaged), `git diff --cached --name-only -z --relative` (staged; works before the first commit), `git ls-files --others --exclude-standard -z` (untracked, relative to `root`), and with `base` `git diff --name-only -z --relative <base>...HEAD`. Any of these failing (non-zero, timeout) → `ChangedFilesError` with the last lines of git's output.
5. Return the sorted, de-duplicated posix paths. Existence and file-type filtering happen in ticket 06, not here.

Level 3: `base` is user input that reaches a subprocess. The checks above (no shell, refuse a leading `-`, verify as a commit before use) are the trust boundary.

## Not in this ticket

- The `--changed` flag, filtering by existence and file type, and affected scopes (ticket 06).

## Done when

- `tests/test_changes.py` (new) builds real git repositories in `tmp_path` (`git init`, a local `user.name`/`user.email`, `git add`, `git commit` through `subprocess.run` with an argv list; mark the module skipped when `shutil.which("git")` is None) and proves: an unstaged edit, a staged new file and an untracked file are all returned; an ignored file (`.gitignore`) is not; a commit on a branch is returned with `base` set to the main branch and not without it; a path with a space and a non-ASCII name come back exactly; a root that is a sub-folder of the work tree returns only its files, relative to it; a fresh repository with no commit returns its staged and untracked files; a non-git folder, `base="-x"`, `base="--output=/tmp/x"` and `base="nope"` each raise `ChangedFilesError` and (for the `-` cases) run no git command (monkeypatch `run_command` to record calls). `python -m pytest tests/test_changes.py -q` passes.
- All existing tests still pass: `python -m pytest -q`.

```check
$ python -m pytest tests/test_changes.py -q
prints passed
needs git on the PATH
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 4, § Decisions (Changed files from git), § Interfaces, § Risks
- map.md § Decisions so far (git diff, ls-files and rev-parse docs)
- `src/pyrepnix/runners/command.py` (`run_command`) — read-only

## Answer

**Built**: `src/pyrepnix/repository/changes.py` (`ChangedFilesError`, `changed_files`), `tests/test_changes.py` (10 tests; test-only commit made first and failed on the missing module).

**Proof**: `python -m pytest tests/test_changes.py -q` printed `10 passed`; `python -m pytest -q` printed `147 passed`; `ruff check . && ruff format --check .` clean; `mypy` printed `Success: no issues found in 28 source files`. Needs git on the PATH (module skips otherwise).

**Decisions**: one `_collect` helper maps timeout, spawn error and non-zero exit to `ChangedFilesError` with the last 5 lines of git output. A leading-`-` base is refused before any `run_command` call. The verify step uses `<base>^{commit}` as the ticket says.

**Shortcuts taken**: none. Non-UTF-8 names and output past `run_command`'s 8 MiB cut are altered or cut silently by `run_command`; not handled here.

**For later tickets**: `changed_files` returns paths relative to `root`, sorted, posix, unfiltered (deleted files are included, since `git diff --name-only` lists them): ticket 06 must filter by existence and file type. Import the module as `pyrepnix.repository.changes` and patch `changes.run_command` in tests.

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
suppress: tests/test_changes.py: calls.append(list(args))  # type: ignore[arg-type]
if a finding is intended, the ticket needs a line like: Floor: allow <category>

## Answer (round 2)

**Review fixes**: the floor guard flagged `# type: ignore[arg-type]` in `tests/test_changes.py`. Removed it: the recorder now has the signature `record(args: list[str], *rest: object, **kwargs: object)` and appends `args`, so no suppression is needed. Proof: `python -m pytest tests/test_changes.py -q` printed `10 passed`; `python -m pytest -q` printed `147 passed`; `ruff check . && ruff format --check .` clean; `mypy` printed `Success: no issues found in 28 source files`; grep for `type: ignore|noqa` in the two files found nothing.
