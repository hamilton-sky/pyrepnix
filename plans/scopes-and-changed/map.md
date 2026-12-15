# Map: scopes-and-changed

## Destination

pyrepnix knows about workspace scopes. `detect_repository` finds the root scope `.` and the members of a uv workspace (or, without one, sub-folders up to depth 3 with their own `pyproject.toml`); `audit` lists them in text and JSON. `check` runs pytest once per scope that has tests, with that scope as cwd, and every result and finding names its scope in JSON, text, SARIF, GitHub and Markdown. `[tool.pyrepnix.scopes."<path>"] categories = {...}` overrides category modes per scope. `check --changed [BASE]` reads the changed files from git, gives file-level providers only those files (skipping those with none), runs pytest only in affected scopes and leaves whole-program providers and baselines alone. Tests, README and CHANGELOG cover it; pyrepnix still has zero runtime dependencies.

**The bar.** `python -m pytest` and `pyrepnix check` both exit 0 on pyrepnix itself; on a fixture uv workspace with two members, `pyrepnix audit --format json` lists 3 scopes, and after editing one `.py` file in one member, `pyrepnix check --changed --format json` runs ruff on only that file and pytest only in that member (proved by `python -m pytest tests/test_check_changed.py -q -k bar`, which prints `1 passed`). Ticket 08 runs exactly that and nothing more.

## How to work this

- See what is ready: `python3 scripts/flow-status.py scopes-and-changed`. Take the lowest numbered READY ticket.
- Claim: set `Status: claimed` in the ticket and save before starting.
- Resolve: write the result under `## Answer`, set `Status: resolved`, then add one line to
  Decisions so far below.
- See the graph: `python3 scripts/flow-status.py scopes-and-changed --mermaid` (coloured by status, drawn on demand).
- Commands live in `commands.md` (frozen). Lessons live in `learnings.md` (append only).
- Status lives only in the ticket files. This map never repeats it.

## Decisions so far

- plan — uv workspace `members` and `exclude` "accept lists of globs" and "include or exclude specific directories as members respectively"; every directory included by `members` and not excluded by `exclude` must contain a `pyproject.toml`; the workspace root is also a member (docs: https://docs.astral.sh/uv/concepts/projects/workspaces). The page does not state the glob base folder; its examples sit in the root `pyproject.toml`, so globs are resolved against the repository root, and exclude is applied after members.
- plan — `git diff A...B` equals `git diff $(git merge-base A B) B`; `--cached`/`--staged` shows staged changes and, on an unborn HEAD, all staged changes; `--relative` run from a sub-folder excludes changes outside it and prints paths relative to it; `-z` with `--name-only` prints unmunged paths separated by NUL instead of quoting them per `core.quotePath` (docs: https://git-scm.com/docs/git-diff).
- plan — `git ls-files --others --exclude-standard` lists untracked files, honouring `.gitignore`, `.git/info/exclude` and the global exclude file (docs: https://git-scm.com/docs/git-ls-files; read by a scout).
- plan — Ruff's `force-exclude` enforces `exclude` and `extend-exclude` "even for paths that are passed to Ruff explicitly"; without it "Ruff will lint any paths passed in directly" (docs: https://docs.astral.sh/ruff/settings/). Ruff check and Ruff format get `--force-exclude` when given changed files.
- plan — isort's `--filter-files` "tells isort to filter files even when they are explicitly passed in as part of the CLI command" (docs: https://isort.readthedocs.io/en/latest/configuration/options.html).
- plan — Black's `force-exclude` configuration option "excludes files even when they are passed explicitly as command-line arguments"; its regular `exclude` applies only during directory discovery (docs: https://black.readthedocs.io/en/latest/integrations/source_version_control.html). pyrepnix adds no Black flag: users who need it set `force-exclude` in `[tool.black]`.
- plan — `git rev-parse --is-inside-work-tree` prints `true` when the working directory is inside the work tree, otherwise `false`; `--verify` errors out unless exactly one parameter names an object, `--quiet` makes that failure silent with a non-zero exit, and `"$VAR^{commit}"` makes sure the name is an existing commit-ish (docs: https://git-scm.com/docs/git-rev-parse). Ticket 05 relies on all three.
- plan — pytest "allows multiple `--ignore` options" to skip directories during collection (docs: https://docs.pytest.org/en/stable/example/pythoncollection.html). The page does not say what a relative path is resolved against; the installed pytest 9.1.1 (`_pytest/main.py`, `pytest_ignore_collect`) turns each with `absolutepath()`, so it is relative to the working directory, which in ticket 03 is the scope folder. Ticket 03 therefore passes member paths relative to the run's folder.
- plan — Bandit skips a directory without `-r` ("use -r flag to scan contents") but scans a file named on the command line "regardless of whether it's in the included file types list", still dropping it when it matches `exclude_dirs` or `--exclude` (installed bandit 1.9.4, `bandit/core/manager.py`, `BanditManager.discover_files` and `_is_file_included`; docs: https://bandit.readthedocs.io/en/latest/start.html shows file arguments such as `bandit examples/*.py`). Ticket 06 passes bandit only changed `.py` source files and drops `-r`.
- plan — codespell checks "specific files or directories (specified via their names or glob patterns)" (docs: https://github.com/codespell-project/codespell); a file named on the command line is still skipped when it matches `--skip`, and hidden files are skipped unless `--check-hidden` (installed codespell 2.4.3, `codespell_lib/_codespell.py`, `main`). Ticket 06 passes it the changed files as they are.
- brief — Decided lines (orchestrator, delegated by the user in auto mode): `--changed` with `--write-baseline` or `--prune-baseline` exits 2; a changed root config file makes every scope affected and runs the file-level providers on `.` as without `--changed`. Spec Story 4 and ticket 06 follow both.
- plan — The installed git here is 2.43.0; `pyrepnix` is installed in editable mode from `src/`, so `pyrepnix check` (the Test gate) runs the code under change.
- plan — `pyrepnix check` on pyrepnix itself finds only `.` (no nested `pyproject.toml`; `.feature-flow` and `.github` are hidden), so the gate's own output stays single-package.

## Open questions

- none. The two earlier questions (root config change, `--changed` with baseline writing) are answered by the brief's Decided lines, recorded above.
- 01 — `scopes.py` holds `Scope`, `detect_scopes`, `scope_of`; `ctx.scopes` filled by `detect_repository`; audit JSON `scopes` and text `Scopes:` line added.
- 02 — `scopes` table parsed into `Config.scope_modes`; `Config.mode(cat, scope)`; `load_config(..., scopes)` rejects unknown scope paths with a suggestion; cli passes `ctx.scopes` paths.
- 03 — pytest runs per scope with tests in a workspace (ids `pytest@<path>`, provider stays `pytest`); results carry `scope`; findings attributed via `Finding.with_scope`; scope-level `off` drops findings; scoped required gives `<cat>@<path>` in missing.
- 04 — reporters show scope in text (name and finding tag), SARIF properties, GitHub title, Markdown Scope column and scoped missing-required line, all only when a scope is set; skipped messages always print.
05 — `repository/changes.py`: `changed_files(root, base, timeout)` runs four git calls via run_command (unstaged, staged, untracked, `base...HEAD`), refuses a leading `-` base, verifies it as a commit, returns sorted relative posix paths including deleted ones; filtering is ticket 06's.
06 — `check --changed [BASE]`: `plan_tasks(changed=)` gives file-level providers (`Provider.file_types`) only their changed files or a `skipped` result, pytest only in affected scopes; a changed root config file runs everything as without `--changed`; baseline flags exit 2 with it.
07 — README Monorepos and workspaces section, commands row, Roadmap line removed; CHANGELOG bullets for scopes and --changed.
08 — bar run on pyrepnix: pytest 159 passed (0), pyrepnix check healthy (0), bar test 1 passed (0).
09 — acceptance round 1: no code change; the one failing test was ruled wrong by the po, left for the tester
