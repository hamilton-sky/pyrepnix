# scopes-and-changed — Spec

## Problem

On a uv workspace or any repository that holds several Python packages, `pyrepnix check` runs every provider once from the root. One root pytest run hides which package failed, findings carry no package, and every run checks everything even when the developer touched one file in one package. RepNix (the JavaScript original) has workspace scopes and `--changed`; pyrepnix should too. Both are already on the README roadmap ("Monorepo and workspace scopes (uv workspaces), and `--changed` to check only what changed").

## Goal and the bar

pyrepnix becomes monorepo-aware. It detects scopes (the root `.` plus workspace members), lists them in `audit`, runs pytest once per scope that has tests (with that scope as the working directory), tags every result and finding with its scope, and lets `[tool.pyrepnix.scopes."<path>"]` override category modes per scope. `pyrepnix check --changed [BASE]` takes the changed files from git and narrows the run: file-level providers get only the changed files, pytest runs only in affected scopes, whole-program providers run as usual. A single-package repository behaves exactly as before, apart from audit listing the one scope `.`. No new runtime dependency; git runs as a subprocess without a shell.

**The bar:** `python -m pytest` and `pyrepnix check` both exit 0 on pyrepnix itself; on a fixture uv workspace with two members, `pyrepnix audit --format json` lists 3 scopes, and after editing one `.py` file in one member, `pyrepnix check --changed --format json` runs ruff on only that file and pytest only in that member (proved by `python -m pytest tests/test_check_changed.py -q -k bar`).

## Stories

### Story 1: See the workspace scopes

**As a** developer on a multi-package repository, **I want** `pyrepnix audit` to list the packages it found, **so that** I know what pyrepnix will check separately.

- [ ] In a repository whose root `pyproject.toml` has `[tool.uv.workspace] members = ["packages/*"]` and two member folders each with a `pyproject.toml`, `pyrepnix audit --format json` prints a `scopes` array with 3 entries: `.` first, then the members sorted by path. Each entry has `path` (posix, relative to the root, `.` for the root), `name` (the scope's `project.name`, else its folder name; for `.` the root's `project.name`, else the root folder name) and `hasTests` (true when a test file lies in the scope and not inside a nested member scope).
- [ ] `exclude` globs in `[tool.uv.workspace]` remove members; a member glob that matches a folder with no `pyproject.toml`, a file, or a path outside the repository root adds nothing.
- [ ] With no `[tool.uv.workspace]`, every sub-folder up to 3 levels below the root that holds its own `pyproject.toml` is a member, except inside virtualenvs (`.venv`, `venv`, `env`), hidden folders (any path part starting with `.`), `node_modules`, `build`, `dist`, `site-packages`, `__pycache__` and `*.egg-info`. A `pyproject.toml` 4 levels down is not a member.
- [ ] `pyrepnix audit` (text) prints a `Scopes:` line listing each scope path with its name.
- [ ] A single-package repository lists exactly one scope `{"path": ".", ...}`; every other part of its audit output is unchanged.

### Story 2: Configure a scope

**As a** maintainer, **I want** to switch a category on, off or to required for one package, **so that** each package is held to its own bar.

- [ ] `[tool.pyrepnix.scopes."packages/a"] categories = { tests = "off" }` in `pyproject.toml` (or `[scopes."packages/a"]` in `pyrepnix.toml`) means pytest does not run in `packages/a`, and findings of that category whose file lies in `packages/a` are dropped from the report; other scopes keep the repo-wide mode.
- [ ] `categories = { tests = "required" }` on a scope that has no test files makes `pyrepnix check` exit 2 and lists `tests@packages/a` under `summary.missingRequired` in JSON (text: `✘ Tests is required in packages/a but has no active provider. Run `pyrepnix audit`.`).
- [ ] A category that is `off` repo-wide but `optional` or `required` in a scope runs its provider, and keeps only the findings in that scope (pytest: only in that scope).
- [ ] An unknown scope path (`scopes."packages/c"` when no such scope was detected) exits 2 with `pyrepnix: invalid configuration: Unknown scope 'packages/c'.` followed by ` Did you mean 'packages/a'?` when one is close. An unknown category, an unknown key inside a scope table, or a mode outside `off`/`optional`/`required` exits 2 with the same message style as the existing configuration errors.
- [ ] A repository with no `scopes` table behaves exactly as before.

### Story 3: Tests per package

**As a** developer on a multi-package repository, **I want** pytest to run per package and every finding to name its package, **so that** I see which package failed.

- [ ] In a repository with at least one member scope, `pyrepnix check --format json` has one `pytest` result per scope with `hasTests` true, each with a `scope` field (`.` for the root) and a `command` run with that scope's folder as the working directory. The root run passes `--ignore=<member>` for every member folder inside it, so no test runs twice.
- [ ] A failing test in `packages/a/tests/test_a.py` becomes a finding with `"scope": "packages/a"` and `"file": "packages/a/tests/test_a.py"` (paths stay relative to the repository root).
- [ ] Findings of providers that run once from the root (ruff, mypy and the rest) carry the `scope` whose path is the longest prefix of the finding's file (`.` when no member contains it, none when the finding has no file).
- [ ] The scope is shown wherever a location is shown: text (`pyrepnix check --details`) prints `[packages/a]` after the location and the result name `pytest [packages/a]`; SARIF results carry `properties.scope`; GitHub annotations carry it in the title (`pytest (tests, packages/a)`); Markdown result tables gain a Scope column and finding lines name the scope.
- [ ] In a single-package repository there is no `scope` field on results or findings, text, SARIF, GitHub and Markdown output are unchanged, and existing baselines still match (finding fingerprints are unchanged).

### Story 4: Check only what changed

**As a** developer, **I want** `pyrepnix check --changed [BASE]` to check only what I touched, **so that** a check before commit or in a pull request is fast and focused.

- [ ] Changed files are the union of unstaged, staged and untracked (not ignored) files in the git work tree; with `BASE`, also the files changed in `BASE...HEAD`. Only files that exist and that pyrepnix's own file walk sees (not under `.venv`, `.git`, `build` and the rest) count.
- [ ] Ruff, Ruff formatter, Black and isort get the changed `.py`/`.pyi` files in place of `.`; Bandit gets the changed `.py` files that are not test files; codespell gets every changed file. Ruff and Ruff formatter also get `--force-exclude` and isort `--filter-files`, so their configured excludes still apply to named files. The result's `command` shows the exact files.
- [ ] A file-level provider with no matching changed file does not run: its result has `"status": "skipped"` and a message saying no changed file matches it, and text output shows `skipped` with that message.
- [ ] pytest runs only in affected scopes: `.` always, plus every member scope holding a changed file. When any root config file changed (`pyproject.toml`, `uv.lock`, `poetry.lock`, `pdm.lock`, `setup.cfg`, `tox.ini`, `ruff.toml`, `.ruff.toml`, `mypy.ini`, `pyrepnix.toml`, `.pre-commit-config.yaml` at the root), every scope is affected, and the file-level providers above run on `.` exactly as without `--changed` (none is skipped), since a config change can change results for every file.
- [ ] Whole-program providers (mypy, pip-audit, deptry, vulture, coverage and every provider not named above) run exactly as without `--changed`. Baseline reading and fail-on rules are unchanged.
- [ ] Outside a git work tree, when git cannot be started, when `BASE` starts with `-`, or when `BASE` is not a valid commit, `check --changed` prints `pyrepnix: ...` on stderr and exits 2 without running any provider.
- [ ] `--changed` with `--write-baseline` or `--prune-baseline` is a usage error (exit 2) and writes nothing: a partial run must never rewrite reviewed baseline entries.

## Scope

In: scope detection (uv workspace members and exclude, or nested `pyproject.toml` up to depth 3), scopes in audit text and JSON, per-scope pytest with scope cwd, scope attribution of results and findings in JSON, text, SARIF, GitHub and Markdown, per-scope category modes in `[tool.pyrepnix.scopes]` and `pyrepnix.toml`, `check --changed [BASE]`, tests, README (commands table, a monorepo section) and CHANGELOG.

Not in scope: per-scope `setup` and `fix`, `fix --changed` (fix keeps running on the whole repository; its re-check is a normal check), scope roles, a `--scope` filter, selecting pytest tests by changed files, non-git version control, scopes in `audit --format markdown`, running providers other than pytest per scope, a `changed` summary block in the JSON report (dropped in the lazy pass; the `command` of each result already shows what ran).

## Happy path

1. A developer runs `pyrepnix audit` in a uv workspace with `packages/a` and `packages/b` → pyrepnix reads `[tool.uv.workspace]`, expands the globs → the output lists `Scopes: . (root-name), packages/a (a), packages/b (b)`.
2. They run `pyrepnix check` → ruff, mypy and the rest run once from the root, pytest runs three times (root with `--ignore=packages/a --ignore=packages/b`, then in each member) → the report shows `pytest [packages/a]` failing with its finding tagged `[packages/a]`.
3. They fix one file `packages/a/src/a/core.py` and run `pyrepnix check --changed` → git reports that one file → ruff runs `ruff check ... --force-exclude packages/a/src/a/core.py`, pytest runs in `.` and `packages/a` only, codespell gets that one file, mypy runs as usual.
4. In CI, `pyrepnix check --changed origin/main` adds the files changed on the branch since its merge base.

## Edge cases

| Trigger | Expected behaviour | Handled in ticket |
|---|---|---|
| `[tool.uv.workspace] members` names a glob matching nothing, a file, a folder with no `pyproject.toml`, or `../x` | Adds no scope; no error | 01 |
| `members` is not a list of strings | Workspace ignored, falls back to the nested `pyproject.toml` walk; a diagnostic is added to the audit | 01 |
| A member `pyproject.toml` that does not parse | Scope still listed with its folder name | 01 |
| Nested member inside a member | The longest matching scope path owns a file; the outer scope's pytest run ignores the inner one | 01, 03 |
| `scopes."."` in config | Allowed: overrides modes for files owned by the root scope only | 02 |
| Scope table in a single-package repository naming `packages/a` | Config error, exit 2, unknown scope | 02 |
| Root pytest run in a workspace collects no tests (all tests live in members) | Root has `hasTests` false, so no root pytest task | 03 |
| pytest prints a node id already relative to the repository root | Kept as is; only a path that exists under the scope folder is prefixed | 03 |
| `tests = "required"` repo-wide and a member with no tests | Not a gap: repo-wide required is satisfied by the active provider as today; only a scope-level `required` asks the scope itself | 03 |
| `--changed` with no changes at all | File-level providers skipped, pytest in `.` only, whole-program providers run | 06 |
| `check --changed lint` | argparse reads `lint` as BASE; not a commit → exit 2 naming it. README says to write `check lint --changed` | 06, 07 |
| A changed file was deleted | Not passed to any provider | 06 |
| A changed path with spaces, quotes or non-ASCII characters | Read with `-z`, passed as one argv item, never through a shell | 05 |
| Root is a sub-folder of the git work tree | Paths come relative to the root (`--relative`; `ls-files` from the root), changes outside it are ignored | 05 |
| A fresh repository with no commit yet | Unstaged, staged and untracked files still work; a BASE is invalid → exit 2 | 05 |
| Ruff/Ruff formatter configured with `exclude`, a changed file is excluded | `--force-exclude` keeps it excluded | 06 |
| A changed root config file (for example only `ruff.toml`) | Every scope's pytest runs and the file-level providers run on `.` as without `--changed` | 06 |
| `--changed` together with `--write-baseline`/`--prune-baseline` | Usage error, exit 2 | 06 |

## Design

```
cli.main
  │ detect_repository(root) ──► ctx (+ ctx.scopes)       [01 scopes.py]
  │ load_config(root, pyproject, scope paths) ──► Config [02 settings.py]
  │ --changed BASE ──► changed_files(root, BASE)         [05 changes.py]
  │                      └─ error ──► stderr, exit 2
  ▼
run_check(ctx, config, only, use_baseline, changed)
  │ plan_tasks: one Task per provider (scope None)
  │             pytest ──► one Task per scope with tests (Task.scope, cwd)
  │             changed: file-level Task.paths or skip    [06]
  ▼
_execute ──► provider.run(RunInput(..., scope, paths)) ──► HealthResult(scope)
  │ attribute findings: scope_of(file) when ctx has members  [03]
  │ drop findings in scopes whose mode is "off"
  ▼
HealthRun ──► reporters (text, JSON, SARIF, GitHub, Markdown) [04]
```

Scopes are a separate pass inside `detect_repository`: the root context is built once as today, and members come from `[tool.uv.workspace]` globs expanded with `Path.glob` against the root, or from the `pyproject.toml` entries already in `ctx.files` (which `_walk` produced, already skipping `IGNORED_DIRS`). No provider other than pytest learns about scopes; the only hooks are a `scope` and a `paths` field on `RunInput` (with a `cwd` property), a `scope`/`paths`/`skip` field on `Task`, and a `scope` field on `HealthResult` (`Finding.scope` already exists and is already part of the fingerprint).

### Decisions

- **Where scope detection runs** — options: A, a separate pass over the root context's `files` plus `Path.glob` for uv globs; B, `detect_repository` once per member folder. Chosen: A. Why: one walk, and a member context would lose the root `.venv` that `find_binary` relies on (uv workspaces share the root environment).
- **How pytest runs in a scope** — options: A, a `scope` on `RunInput` with a `cwd` property (`_exec` runs in `inp.cwd`), keeping the root context for binaries and config; B, a per-scope `RepositoryContext` whose `root` is the scope. Chosen: A, for the same reason as above and because only `_exec` changes.
- **Root pytest in a workspace** — options: A, pass `--ignore=<member>` for every member scope inside the scope being run; B, run the root as is and accept member tests twice. Chosen: A. Why: the brief wants each finding attributed to one scope, and running tests twice doubles findings and time.
- **pytest finding paths** — options: A, keep paths relative to the repository root by prefixing the scope folder when `ctx.has_file(scope/file)`; B, keep the paths pytest printed (relative to the scope). Chosen: A. Why: SARIF and GitHub annotations need repository-relative paths.
- **Scope on single-package output** — options: A, leave `scope` unset (None) when the only scope is `.`; B, set `scope: "."` everywhere. Chosen: A. Why: the brief says a single-package repository's output is unchanged; the fingerprint already treats None as `.`, so baselines match either way.
- **Fingerprints in a workspace** — options: A, keep the existing scheme (scope is part of the fingerprint, as in RepNix); B, force `.` into the fingerprint. Chosen: A. Why: "baseline handling is unchanged" and `Finding.__post_init__` already does it. Effect: a workspace baseline written before this feature sees member findings as new once (`--write-baseline` refreshes it); 0.1.0 is unreleased (CHANGELOG), so no published user has such a baseline.
- **Scope-level `required` gap** — options: A, add `"<category>@<scope>"` strings to the existing `missing_required` list; B, a new `missingRequiredScopes` structure in JSON. Chosen: A. Why: keeps the JSON type (list of strings) and the exit-2 rule; reporters split on `@` to print a label.
- **Changed files from git** — options: A, `git diff --name-only -z --relative` (unstaged), the same with `--cached` (staged), `git ls-files --others --exclude-standard -z` (untracked), and with BASE `git diff --name-only -z --relative BASE...HEAD`; B, one `git status --porcelain -z`. Chosen: A. Why: `--relative` restricts to and relativizes against the root when it is a sub-folder, `--cached` works before the first commit, and name-only output needs no status parsing (docs in map.md). B prints paths relative to the top of the work tree and pairs renames.
- **Root config change and file-level providers** — options: A, file-level providers still get only the matching changed files while every scope's pytest runs; B, a root config change makes every scope affected and runs the file-level providers on `.` as without `--changed`. Chosen: B, set by the brief's Decided line (a config change can change results for every file). Whole-program providers run as usual either way.
- **`--changed` with baseline writing** — options: A, a usage error (exit 2); B, allow it. Chosen: A, set by the brief's Decided line: `write_baseline` replaces entries with the current findings, so a partial run would delete reviewed entries (data loss). Baseline reading and matching stay unchanged.
- **Explicit files and tool excludes** — Ruff and Ruff formatter get `--force-exclude`, isort `--filter-files`, so named files still honour configured excludes (docs in map.md). Black takes `force-exclude` from its own configuration; nothing is added.
- **Story depths** — Story scopes (01 to 04) is `strict`: it changes `plan_tasks`/`run_check`, the code behind the project's gate, and check's exit code. Story changed (05 to 07) is `strict`: it passes a user-supplied git ref to a subprocess and narrows what the gate runs.

## Interfaces

CLI:
- `pyrepnix audit [--format json]`: JSON gains top-level `"scopes": [{"path": str, "name": str, "hasTests": bool}, ...]`, `.` first, members sorted by path. Text gains one line `Scopes: <path> (<name>), ...` after the Roles line.
- `pyrepnix check [category] [--changed [BASE]] ...`: `--changed` takes an optional BASE (`--changed=BASE` or `--changed BASE`). Exit codes unchanged (0 healthy, 1 findings, 2 error/missing required); `--changed` failures and `--changed` with `--write-baseline`/`--prune-baseline` exit 2.
- `check --format json`: each result may carry `"scope": str` (per-scope pytest runs only); each finding carries `"scope": str` in a repository with member scopes; a skipped provider has `"status": "skipped"` and `"message"`; `summary.missingRequired` may hold `"<category>@<scope path>"` entries.
- SARIF: `results[].properties.scope` when the finding has a scope.

Configuration (`[tool.pyrepnix]` or `pyrepnix.toml`):
```toml
[tool.pyrepnix.scopes."packages/a"]
categories = { tests = "off", types = "required" }
```
Allowed keys in a scope table: `categories` only. Values: `"off" | "optional" | "required"` (or `{ mode = "..." }`, as in the top-level `categories`).

Python (for tests):
- `pyrepnix.repository.scopes.Scope(path: str, name: str, has_tests: bool)`, `detect_scopes(root: Path, pyproject: dict, files: list[str], test_files: list[str]) -> tuple[list[Scope], list[str]]` (scopes and diagnostics), `scope_of(path: str | None, scopes: list[Scope]) -> str | None`.
- `RepositoryContext.scopes: list[Scope]` (always holds `.` first).
- `pyrepnix.config.settings.Config.scope_modes: dict[str, dict[str, str]]`, `Config.mode(category: str, scope: str | None = None) -> str`; `load_config(root, pyproject, scopes: Collection[str] | None = None)` validates scope paths when `scopes` is given.
- `pyrepnix.repository.changes.changed_files(root: Path, base: str | None = None, timeout: float = 60) -> list[str]` returns sorted, de-duplicated posix paths relative to `root`; raises `ChangedFilesError` (message suitable for `pyrepnix: <message>`).
- `pyrepnix.check.run_check(ctx, config, only=None, use_baseline=True, changed: Collection[str] | None = None)`; `ROOT_CONFIG_FILES` in `pyrepnix.check`.
- `HealthResult.scope: str | None`; `Task.scope`, `Task.paths`, `Task.skip`; `RunInput.scope: str | None` with a `cwd` property, `RunInput.paths: list[str] | None`; `Provider.file_types: tuple[str, ...] | None` (None: whole-program; `("*",)`: any file).

## Migration and compatibility

Single-package repositories: identical check output and fingerprints; audit gains the `scopes` array and the `Scopes:` line. Workspaces: pytest results split per scope, pytest finding paths become repository-relative, findings gain `scope`, so a baseline written before this feature sees member findings as new once; run `pyrepnix check --write-baseline` to refresh. `load_config`'s new parameter is optional, so existing callers (tests, `fix`) keep working.

## Risks

- A wrong `plan_tasks` change could silently drop gate categories — tickets 03 and 06 are level 3 with tests that `run_check` without `changed` runs the same providers as before on the `repo` fixture.
- A user-supplied BASE reaches `git` — never a shell (`run_command`), refused when it starts with `-`, validated with `git rev-parse --verify --quiet <BASE>^{commit}` before use (map.md, git rev-parse docs).
- Tools may handle explicitly named files differently from a folder walk — codespell and Bandit still apply their `--skip`/`exclude_dirs` globs to named files, Black only its `force-exclude` (map.md); named files are also filtered through pyrepnix's own walk (`ctx.has_file`), so virtualenvs and build output are never passed.
- Coverage of new code must keep `fail_under = 80` — every ticket adds its own tests.
