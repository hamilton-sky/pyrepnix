# pyrepnix

**Keep your Python repositories from missing the guardrails you meant to add.**

pyrepnix is a local-first CLI that inventories the checks already protecting a Python repository, shows the useful gaps without duplicating your tooling, and runs every active check as one report with one exit code.

It is a Python port of [**RepNix**](https://github.com/zakaihamilton/repnix) by the RepNix contributors. RepNix does this for JavaScript and TypeScript repositories. pyrepnix brings the same workflow, health categories, report formats, and baseline model to Python projects. It uses the standard library on Python 3.11+ and adds `tomli` on Python 3.10. See [Credits](#credits).

pyrepnix orchestrates the tools you choose. It does not replace ruff, mypy, pytest, coverage.py, Bandit, pip-audit, or anything else you already run.

## Get started

Install with **Python 3.10+** using `pipx install pyrepnix` or `uv tool install pyrepnix`. From a Python project you trust, try these commands in order.

```bash
pyrepnix audit          # See which tools the project already uses
pyrepnix setup --plan   # Preview suggested changes without installing anything
pyrepnix check          # Run the active tools, including project tests
```

Run `pyrepnix` for a quick start or `pyrepnix check --help` for examples. To use the latest code on `main`, install with `pipx install git+https://github.com/hamilton-sky/pyrepnix`.

### Reading a check

The short report shows the first new finding from each tool. For example, a lint check might show this.

```text
Linting
  ✘ Ruff                  1 finding 0.1s
      src/demo.py:4:8  F401: `os` imported but unused

Result: findings — 1 finding
```

Here `src/demo.py:4:8` means line 4, column 8. Run `pyrepnix check lint --details` for more context. To let the active linters edit the files and re-check them, run `pyrepnix fix lint`. If no checks ran, use `pyrepnix audit --details` to see what is missing.

**Categories and providers** answer different questions. A category is what to check, such as `lint`. A provider is the tool that does the work, such as `ruff`. Run `pyrepnix categories` to list both.

```bash
pyrepnix setup --plan --select ruff pytest  # Also accepts ruff,pytest
pyrepnix check lint --changed               # Category goes before --changed
pyrepnix check tests -C ../another-project
```

## The workflow

```text
audit → setup → check → fix
```

1. **Audit** the repository without modifying it. pyrepnix reads `pyproject.toml` (PEP 621, PEP 735 dependency groups, Poetry, uv, PDM, Hatch), `requirements*.txt`, `setup.cfg`, `tox.ini`, lock files, pre-commit, Makefile, nox, and GitHub Actions workflows to see which tools are installed, configured, and used.
2. **Set up** the recommendations that fit. `pyrepnix setup --plan` previews the dev packages, the install command for your environment manager (`uv add --dev …`, `poetry add --group dev …`, and so on) and the `[tool.X]` sections it would add, including mypy's file targets. `pyrepnix setup` applies that plan after you confirm.
3. **Check** all active providers with one command, in parallel, with timeouts. Then run `pyrepnix fix` to run the auto-fixers of the active providers (such as `ruff --fix`) and re-check.

A tool counts as **active** only when the project has it (declared as a dependency, in the project's virtual environment, or a standalone binary such as gitleaks) **and** it is configured, used in the project's automation, or works with zero configuration. A linter that merely happens to be installed on your machine does not count as coverage.

## Commands

| Command | Purpose | Changes files? |
| --- | --- | :---: |
| `pyrepnix audit [--details] [--format text\|json\|markdown]` | See what the repository checks, what is missing, and why it matters. | No |
| `pyrepnix check` | Run all active health checks and get a short result. | No |
| `pyrepnix check <category>` | Run one category, such as `dead-code` or `security`. | No |
| `pyrepnix check [category] --changed [BASE]` | Check only what changed in git (and since `BASE`). See [Monorepos and workspaces](#monorepos-and-workspaces). | No |
| `pyrepnix check --details` | Show findings, locations, remediation, and baseline state. | No |
| `pyrepnix check --format json\|sarif\|github\|markdown` | Machine-readable output, SARIF 2.1.0 for code scanning, GitHub annotations, or AI-ready Markdown. | No |
| `pyrepnix check --only-new --output <file>` | Show only findings that are not in the baseline, written to a file. | Optional file |
| `pyrepnix check --write-baseline` | Record reviewed current findings so CI fails only on new ones. | Yes |
| `pyrepnix check --prune-baseline` | Remove resolved findings from the baseline without absorbing new ones. | Yes |
| `pyrepnix setup --plan [--format json] [--select ids]` | Preview the packages, install command, and `[tool.X]` sections to add. `--select` plans the listed provider ids instead of the baseline. | No |
| `pyrepnix setup [--yes]` | Show the plan, ask `Apply this plan? [y/N]`, append the sections to `pyproject.toml`, and run the install command. Off a terminal it needs `--yes`. | Yes |
| `pyrepnix setup --apply-plan <file> [--yes]` | Apply a plan saved with `setup --plan --format json`, only if the repository still matches it. | Yes |
| `pyrepnix fix [category] [--no-check]` | Run the active providers' auto-fixers, then re-check the fixed categories. | Yes |
| `pyrepnix categories` | List health categories and their provider IDs. | No |

Use `-C <path>` before or after the command to point at another repository. With `--changed`, the next positional argument is a Git revision. Use `pyrepnix check lint --changed origin/main` to include committed changes.

### Exit codes

`setup` and `fix` use the same codes. `setup` exits `0` when it applied the plan or had nothing to add, `1` when you declined, and `2` when it refused or failed (an unknown provider id, a plan with conflicts, a saved plan that no longer matches, a failing install, or no `--yes` when input is not a terminal). `fix` exits with the exit code of its re-check, `0` with `--no-check`, and `2` when a fixer failed.

- `0`: all checks passed at the configured severity threshold.
- `1`: one or more new findings reached the threshold.
- `2`: a check could not run (tool missing, crashed, timed out), the configuration is invalid, or a `required` category has no active provider. This is different from a code finding.

## Health categories and built-in providers

The category ids match RepNix's, so reports from both tools line up. Front-end categories (bundle size, CSS, visual regression, and similar) are left out.

| Category | What it protects | Providers |
| --- | --- | --- |
| `types` | Type safety | mypy, Pyright |
| `lint` | Linting | Ruff, Flake8, Pylint |
| `format` | Formatting | Ruff formatter, Black, isort |
| `tests` | Tests | pytest, unittest (standard library, when pytest is not used), the project's own test command (`tests/run.sh` or `[tool.pyrepnix.tests] command`) |
| `coverage` | Test coverage | coverage.py (with an optional minimum) |
| `dead-code` | Unused code and dependencies | Vulture, deptry |
| `duplication` | Repeated code | Pylint (`duplicate-code`) |
| `security` | Vulnerable dependencies | pip-audit, OSV-Scanner |
| `code-security` | Source code security | Bandit, Semgrep (with your `.semgrep.yml`) |
| `property-testing` | Property-based testing | Hypothesis (runs inside pytest) |
| `architecture` | Import boundaries | Import Linter |
| `secrets` | Committed credentials | Gitleaks |
| `licenses` | License policy | pip-licenses (with your allow/deny lists) |
| `documentation` | Docs and docstrings | codespell, interrogate |
| `release` | Release metadata | built-in check (version, description, readme, license, changelog) |
| `ci` | GitHub Actions workflows | actionlint, zizmor |
| `package-health` | What PyPI consumers get | validate-pyproject, twine check, built-in check of the PyPI publishing workflow (trusted publishing) |

The catalog lives in [`src/pyrepnix/providers/catalog.py`](src/pyrepnix/providers/catalog.py).

## Configuration

Configuration is optional. Put it in `pyproject.toml` under `[tool.pyrepnix]`, or in a `pyrepnix.toml` file at the repository root (same keys, no `tool.pyrepnix` prefix). Unknown keys and category names fail with a suggestion.

```toml
[tool.pyrepnix]
severity-threshold = "warning"   # info | warning | error

[tool.pyrepnix.categories]
tests = "required"               # required | optional | off
dead-code = { mode = "required" }
architecture = "off"

[tool.pyrepnix.execution]
jobs = 2
timeout-seconds = 300

[tool.pyrepnix.tests]
command = "bash tests/run.sh"    # the project's own test command; replaces pytest and unittest
timeout-seconds = 1800           # tests and coverage only; default: 1800, or execution.timeout-seconds if higher

[tool.pyrepnix.baseline]
path = ".pyrepnix-baseline.json"
fail-on = "new"                  # new | all

[tool.pyrepnix.policies]
licenses = { allow = ["MIT", "Apache-2.0", "BSD-3-Clause"], deny = ["GPL-3.0"] }
coverage = { lines = 80 }

[tool.pyrepnix.providers]
disable = ["pylint"]

[[tool.pyrepnix.custom-checks]]
id = "migrations"
name = "Django migrations are up to date"
category = "tests"
command = ["python", "manage.py", "makemigrations", "--check", "--dry-run"]
severity = "error"
```

**Tests.** pyrepnix runs pytest when the project uses it, otherwise `python -m unittest discover`. A runner script at a conventional path (`tests/run.sh`, `tests/run_tests.sh`, `scripts/test.sh`, `scripts/run_tests.sh`, `run_tests.sh`, `test.sh`, ...) replaces unittest discovery, and `[tool.pyrepnix.tests] command` replaces both pytest and unittest. A non-zero exit is one finding with the end of the output.

## Monorepos and workspaces

pyrepnix finds the packages of a repository, runs pytest once in each, and names the package on every result and finding. A single-package repository behaves as before, except that `pyrepnix audit` lists one scope, `.`.

**Scopes.** The root `.` is always a scope. Members come from `[tool.uv.workspace]`: the folders matched by `members`, minus those matched by `exclude`, that hold a `pyproject.toml` (globs are resolved from the repository root). Without a uv workspace, every folder up to depth 3 with its own `pyproject.toml` is a member. Hidden folders (such as `.venv` and `.github`) and the folders pyrepnix never walks (`.git`, `build`, and the like) are skipped. `pyrepnix audit` lists them (`Scopes:` line in text, `scopes` array in JSON).

**Per-scope pytest.** In a repository with members, pytest runs once per scope that has tests, with that scope as the working directory. The root run passes `--ignore=<member>` for every member inside it, so no test runs twice. Each `pytest` result carries a `scope` field, and findings of any provider carry the scope whose folder holds their file. Text output shows `[packages/a]` after the location, SARIF has `properties.scope`, GitHub annotation titles include the scope, and Markdown tables gain a Scope column. File paths stay relative to the repository root. A baseline written before the repository had members sees member findings as new once: run `pyrepnix check --write-baseline` to refresh it.

**Per-scope configuration.** Override category modes for one scope. The path must be a detected scope, or the configuration fails with a suggestion.

```toml
[tool.pyrepnix.scopes."packages/a"]
categories = { tests = "off", lint = "required" }   # off | optional | required
```

In `pyrepnix.toml`, write `[scopes."packages/a"]`. `off` drops that category's findings for files in the scope (pytest does not run there). A category that is `off` repo-wide but `optional` or `required` in a scope runs and keeps only that scope's findings. A scope-level `required` with no active provider in that scope exits `2` and lists `<category>@<scope>` (for example `tests@packages/a`) under `summary.missingRequired`.

### Check only what changed

`pyrepnix check --changed` takes the changed files from git: unstaged, staged and untracked files (not ignored ones). With `pyrepnix check --changed origin/main`, it adds the files changed in `origin/main...HEAD`. Deleted files and files pyrepnix does not walk are left out.

- Ruff, Ruff formatter, Black and isort get the changed `.py` and `.pyi` files instead of `.`. Ruff and Ruff formatter also get `--force-exclude` and isort `--filter-files`, so your configured excludes still apply. Bandit gets the changed `.py` source files (not test files). codespell gets every changed file.
- A provider with no matching changed file is `skipped`, with a message saying so.
- pytest runs in `.` and in every scope that holds a changed file.
- If a root config file changed (`pyproject.toml`, `uv.lock`, `poetry.lock`, `pdm.lock`, `setup.cfg`, `tox.ini`, `ruff.toml`, `.ruff.toml`, `mypy.ini`, `pyrepnix.toml`, `.pre-commit-config.yaml`), every scope is affected and the file-level providers above run on the whole tree, as without `--changed`.
- Whole-program providers (mypy, pip-audit, deptry, vulture, coverage and all others) run as without `--changed`. Baselines are read as usual.
- It exits `2`, running nothing, outside a git work tree, when git cannot start, when `BASE` starts with `-` or is not a commit, and when combined with `--write-baseline` or `--prune-baseline` (a partial run must not rewrite reviewed entries).

Put the category before the flag: write `pyrepnix check lint --changed`, not `pyrepnix check --changed lint`, which reads `lint` as `BASE`.

## Baselines for gradual adoption

Review `pyrepnix check --details`, then run `pyrepnix check --write-baseline`. Findings are then classified as new, existing, or resolved, and only new findings fail. Check errors and missing required categories are never hidden by a baseline. Fingerprints ignore message wording, so a reworded finding at the same place still matches.

Baseline writing and pruning require a full check, so they cannot be combined with a category or `--changed`. Missing required checks and provider errors leave the baseline unchanged. If the configured file already exists, it must be a valid baseline. Partial or incomplete checks with a baseline report `resolvedFindings` as `null` in JSON.

`--only-new` filters the displayed findings in every report format. Summary totals and the exit code still reflect the full check and your configured `fail-on` policy.

## Using it in CI

```yaml
- run: pipx install pyrepnix
- run: pyrepnix check --format github   # inline annotations on the pull request
```

Or upload `pyrepnix check --format sarif --output pyrepnix.sarif` to GitHub code scanning.

## Security and trust

pyrepnix itself makes no network calls and installs nothing unless you run `pyrepnix setup`. `setup` asks first (or needs `--yes`), only appends to `pyproject.toml` (existing bytes and `[tool.X]` sections are never rewritten), and recomputes a saved plan before applying it, so the commands run never come from the plan file. It runs tools with argument lists (never a shell) from the project's own virtual environment (`.venv`, `venv`), from `uv run --no-sync`, `poetry run` and similar, or from `PATH`. Running a check still executes project code: pytest or unittest runs your tests (once: when coverage.py is active, the suite runs under coverage and both results come from that run). Some providers you choose may use the network themselves; for example, pip-audit queries PyPI and OSV.

## Development

```bash
uv sync                    # or: pip install -e . pytest ruff mypy coverage
uv run pytest
uv run pytest plans/setup-and-fix/acceptance -q
uv run pytest plans/scopes-and-changed/acceptance -q
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pyrepnix check      # pyrepnix checks itself
```

## Credits

pyrepnix is a port of [RepNix](https://github.com/zakaihamilton/repnix), Copyright (c) 2026 RepNix contributors, released under the MIT License. Its architecture (repository detection → provider catalog → health runner → reporters), the audit and check workflow, the health category model, the finding fingerprint scheme, the baseline format, exit codes, and much of the user-facing wording come from RepNix. The full RepNix license is reproduced in [NOTICE](NOTICE).

## License

[MIT](LICENSE). See [NOTICE](NOTICE) for the RepNix license.
