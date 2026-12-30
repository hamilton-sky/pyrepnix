# pyrepnix

**Keep your Python repositories from missing the guardrails you meant to add.**

pyrepnix is a local-first CLI that inventories the checks already protecting a Python repository, shows the useful gaps without duplicating your tooling, and runs every active check as one report with one exit code.

It is a Python port of [**RepNix**](https://github.com/zakaihamilton/repnix) by the RepNix contributors. RepNix does this for JavaScript and TypeScript repositories. pyrepnix brings the same workflow, health categories, report formats, and baseline model to Python projects. It depends on `packaging` and adds `tomli` on Python 3.10. See [Credits](#credits).

pyrepnix orchestrates the tools you choose. It does not replace ruff, mypy, pytest, coverage.py, Bandit, pip-audit, or anything else you already run.

## Integrating with PyRepnix 1.x

Use the [typed Python API](docs/api.md) to inspect a repository, preview a run or execute checks. Add an installed provider with the [plugin SDK](docs/plugins.md). Run `pyrepnix schema` to list the [bundled JSON schemas](docs/schemas.md) or `pyrepnix schema check` to export one. See the [upgrade guide](docs/migration.md) for baseline compatibility and the 1.x support policy.

## Optional integrations

Start with `pyrepnix setup --interactive` to see the repository inventory. Enter `gaps` for ranked suggestions, `why mypy` to review a recommendation, or `preview mypy` to see the plan and return to selection. Enter `q` to exit before applying.

Select optional checks in your project configuration. Audit and planning never execute these integrations.

- [Framework checks](docs/frameworks.md) support Django deployment settings and migration drift, plus static analysis of literal FastAPI and Flask routes.
- [Python quality checks](docs/python-quality.md) measure function complexity, compare statement blocks and identify local import cycles.
- [Infrastructure checks](docs/infrastructure.md) use separately installed Checkov or Trivy binaries for defensive configuration review.

## Workspace verification

Use `pyrepnix audit --scopes` to see detected capabilities and ranked suggestions for each package. `pyrepnix explain lint` shows why a category applies. Both inspect configuration without running providers. `pyrepnix graph` lists local dependencies from consumer to dependency. These commands support `--format json`.

- [Require evidence for scoped checks](docs/verification.md) with `pyrepnix check --strict`. Explicit member requirements for lint, format, types, tests and property testing also enforce evidence on ordinary runs.
- Use `pyrepnix check monorepo` to find incompatible dependency pins and conflicting Python requirements. Add `[tool.pyrepnix.workspace]` for full checks. Set `check-dependency-consistency` or `check-python-versions` to false to disable either check. This compares declarations in the checkout and does not resolve the entire dependency environment.
- [Inspect the built package](docs/artifacts.md) with `pyrepnix check package-health --build` on a trusted checkout. Installation and imports require additional opt-in settings.
- [Preview GitHub Actions](docs/github-actions.md) with `pyrepnix setup --ci github --plan`. Read about [setup recovery](docs/transactions.md) and [diagnostic redaction](docs/diagnostic-safety.md).

Under `[tool.pyrepnix.policies.coverage]`, set `branches` or `changed-lines` to a percentage from 0 to 100 to require coverage.py JSON evidence. Changed lines are executable lines added in Python source files compared with HEAD, or with the merge base for `check coverage --changed BASE`. New untracked source files are included. A changed source file missing from the report produces an incomplete check. A renamed file may count as newly added.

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
| `pyrepnix check --plugin NAME` | Run an explicitly selected installed provider alongside the built-ins. | Executes plugin code |
| `pyrepnix check --incremental` | [Select changes since the last successful clean run](docs/incremental.md) | Local checkpoint |
| `pyrepnix check --cache` | Reuse eligible Ruff, [Python quality](docs/quality-cache.md), API compatibility and saved benchmark comparison results. | Local cache |
| `pyrepnix check --record` | Store a full check summary for comparison. | Local history |
| `pyrepnix check --dashboard` | Browse the current full check alongside previous recordings. | Only with `--record` |
| `pyrepnix dashboard [--once]` | Browse saved checks without running providers. | No |
| `pyrepnix history [--limit N] [--format json]` | Compare recorded checks for this checkout. | No |
| `pyrepnix snapshot api [--overwrite]` | Record or deliberately replace an API reference. | Yes |
| `pyrepnix check --plan [--history FILE]` | Preview selected providers, scope, reasons and previous durations. | No |
| `pyrepnix check tests --isolated-imports [FILE_OR_DIR]` | Import test modules independently without running the suite. | Runs project code |
| `pyrepnix check tests --probes [ID]` | Run the selected project probes on matching platforms. | Runs project code |
| `pyrepnix ci-timing JOBS.json [--compare PREVIOUS.json]` | Explain queue time, setup, execution and the last job to finish. | No |
| `pyrepnix check --details` | Show findings, locations, remediation, and baseline state. | No |
| `pyrepnix editor vscode` | [Export a VS Code task and problem matcher](docs/editors.md). | No |
| `pyrepnix check --format editor` | Print file, line and column diagnostics for quickfix lists. | Runs project code |
| `pyrepnix check --format html --output report.html` | [Create a standalone offline HTML report](docs/html.md). | Writes report |
| `pyrepnix check --format json\|sarif\|github\|markdown` | Machine-readable output, SARIF 2.1.0 for code scanning, GitHub annotations, or AI-ready Markdown. | No |
| `pyrepnix check --only-new --output <file>` | Show only findings that are not in the baseline, written to a file. | Optional file |
| `pyrepnix check --write-baseline` | Record reviewed current findings so CI fails only on new ones. | Yes |
| `pyrepnix check --prune-baseline` | Remove resolved findings from the baseline without absorbing new ones. | Yes |
| `pyrepnix setup --plan [--format json] [--select ids]` | Preview the packages, install command, and `[tool.X]` sections to add. `--select` plans the listed provider ids instead of the baseline. | No |
| `pyrepnix setup --interactive` | Choose tools by name or number in a terminal, then review and confirm the plan. | After confirmation |
| `pyrepnix sync PATH [PATH ...] [--dry-run]` | Preview setup across trusted repositories. Omit `--dry-run` to apply after confirmation. | On apply |
| `pyrepnix sync PATH [PATH ...] --ci` | Check for pending setup steps and exit 1 if any remain. | No |
| `pyrepnix setup [--yes]` | Show the plan, ask `Apply this plan? [y/N]`, append the sections to `pyproject.toml`, and run the install command. Off a terminal it needs `--yes`. | Yes |
| `pyrepnix setup --apply-plan <file> [--yes]` | Apply a plan saved with `setup --plan --format json`, only if the repository still matches it. | Yes |
| `pyrepnix fix [category] [--no-check]` | Run the active providers' auto-fixers, then re-check the fixed categories. | Yes |
| `pyrepnix categories` | List health categories and their provider IDs. | No |

Use `-C <path>` before or after the command to point at another repository. With `--changed`, the next positional argument is a Git revision. Use `pyrepnix check lint --changed origin/main` to include committed changes.

### Set up several projects

```bash
pyrepnix setup --interactive
pyrepnix sync ./api ./worker --dry-run --select ruff pytest
pyrepnix sync ./api ./worker --ci --select ruff pytest
pyrepnix sync ./api ./worker --select ruff pytest
```

Give `sync` explicit, non-overlapping directories relative to `-C` or the current directory. Put provider IDs after the paths. The default selection uses each project's recommendations. Review mode shows each plan and asks once. For unattended application to trusted projects, pass `--yes`. Both `--ci` and `--dry-run` are read-only and reject `--yes`. Manual steps count as pending in CI.

Before applying changes, sync checks all the targets. It stops at the first installation failure and leaves previously completed repositories in place. If an installer fails, pyrepnix attempts [transaction recovery](docs/transactions.md) for managed edits and supported lockfiles. It preserves intervening changes and prints recovery instructions. Review the manifest, lockfiles and environment for changes made by the installer.

### Exit codes

`setup` and `fix` use the same codes. `setup` exits `0` when it applied the plan or had nothing to add, `1` when you declined, and `2` when it refused or failed (an unknown provider id, a plan with conflicts, a saved plan that no longer matches, a failing install, or no `--yes` when input is not a terminal). `fix` exits with the exit code of its re-check, `0` with `--no-check`, and `2` when a fixer failed.

- `0`: all checks passed at the configured severity threshold.
- `1`: one or more new findings reached the threshold.
- `2`: a check could not run (tool missing, crashed, timed out), the configuration is invalid, or a `required` category has no active provider. This is different from a code finding.

## Health categories and built-in providers

The category ids match RepNix's, so reports from both tools line up. Browser suites are opt-in. Bundle size and CSS analysis remain outside the built-in checks.

| Category | What it protects | Providers |
| --- | --- | --- |
| `types` | Type safety | mypy, Pyright |
| `lint` | Linting | Ruff, Flake8, Pylint, native complexity |
| `format` | Formatting | Ruff formatter, Black, isort |
| `tests` | Tests | pytest, unittest (standard library, when pytest is not used), the project's own test command (`tests/run.sh` or `[tool.pyrepnix.tests] command`) |
| `coverage` | Test coverage | coverage.py (with an optional minimum) |
| `dead-code` | Unused code and dependencies | Vulture, deptry |
| `duplication` | Repeated code | Pylint (`duplicate-code`), native duplicate blocks |
| `security` | Vulnerable dependencies | pip-audit, OSV-Scanner |
| `code-security` | Source and infrastructure configuration | Bandit, Semgrep, Checkov, Trivy |
| `framework` | Deployment settings, migrations and routes | Django, FastAPI, Flask |
| `property-testing` | Property-based testing | Hypothesis (runs inside pytest) |
| `api-compatibility` | Breaking public API changes | Static Python signature comparison |
| `performance` | Benchmark slowdowns and per-test mean and p95 limits | Run pytest-benchmark or compare saved JSON reports |
| `interactions`, `visual-regression`, `runtime-accessibility` | Browser behavior, screenshots and accessibility | [Project-owned pytest-playwright suites](docs/browser.md) |
| `monorepo` | Workspace dependency and Python requirements | Built-in consistency check |
| `architecture` | Import boundaries | Import Linter, native import cycle detection |
| `secrets` | Committed credentials | Gitleaks |
| `licenses` | License policy | pip-licenses (with your allow/deny lists) |
| `documentation` | Docs and docstrings | codespell, interrogate |
| `release` | Release metadata | built-in check (version, description, readme, license, changelog) |
| `ci` | GitHub Actions workflows | actionlint, zizmor |
| `package-health` | What PyPI consumers get | validate-pyproject, twine check, built-in check of the PyPI publishing workflow (trusted publishing) |

Use `pyrepnix check property-testing` to run the pytest suite that carries Hypothesis tests. This includes ordinary pytest tests. A full check shares the run with the tests category. When selected explicitly or required, this check needs at least one Hypothesis test to reach pytest’s call phase without being skipped. A temporary pytest plugin observes execution. Missing providers, deselected properties and all-skipped properties give exit 2. Test counts cover the whole suite. Each property counts as one test regardless of how many examples Hypothesis generates.

The catalog lives in [`src/pyrepnix/providers/catalog.py`](src/pyrepnix/providers/catalog.py).

## Extensions and regression checks

- [Install a trusted provider plugin](docs/plugins.md) and select it by name with `--plugin` on `audit`, `check` or `categories`. The [example package](examples/provider-plugin/) checks for a README.
- [Distribute versioned policies](docs/registry.md). Publish to a central directory, synchronize a trusted version and SHA256 from a shared folder or HTTPS, then use the pinned reference offline. Only an explicit registry sync can download a remote policy.
- [Apply an organization policy](docs/organization.md). Use `pyrepnix policy policy.toml service-a service-b` to inspect drift and `pyrepnix check --policy policy.toml` to enforce it.
- [Schedule dependent checks and reuse results](docs/execution.md). Add `depends-on = ["ruff"]` to a custom check to require a successful lint run first. Use `check --plan` to trace indirect dependencies, cycles and blocked checks. Use `--cache` for repeated local Ruff, Python quality, static API and saved benchmark comparisons. Baseline writes require fresh results.
- [Compare public APIs and benchmark results](docs/regressions.md). Configure the source paths and run `pyrepnix snapshot api` on a known-good revision. Run `pyrepnix check api-compatibility` after an edit. For performance, set a reference report and choose either `run = true` to measure the checkout or `report` to compare saved data. Run `pyrepnix check performance`. An explicit request without configured inputs exits 2.

### Dashboard and historical trends

```sh
pyrepnix check --record --dashboard
pyrepnix check --record --format json --output report.json
pyrepnix dashboard
pyrepnix history --limit 10 --format json
```

Use **o** and **n** for older and newer runs, **j** and **k** to page through providers, **f** to filter to issues, **s** to sort by duration and **q** to quit. Use `dashboard --once` for a static view. Piped output is automatically static. A star after a revision marks uncommitted changes.

Only `check --record` stores a summary. `check --dashboard` runs checks and keeps the same exit code. Without `--record` the current run is transient. The standalone `history` and `dashboard` commands read existing summaries without running checks or loading repository configuration. Both default to the last 20 checks. Use `--limit` to select 1–200 records.

History includes timestamps, Git revision and dirty state, provider IDs, scopes, statuses, test totals, finding counts, timings and cache hits. It omits commands, raw output and finding messages. Each checkout's resolved path identifies a separate SQLite file under `$XDG_STATE_HOME/pyrepnix/history` (default `~/.local/state/pyrepnix/history`). The latest 200 full checks are retained, including incomplete runs. Partial checks and baseline writes cannot be recorded. The change summary compares the latest two complete runs only when their providers, scopes and recorded category and severity policies match. Check durations can differ with cache use and machine load. The older `check --plan --history FILE` option still reads a JSON report for estimates.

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

Native test discovery that finds no tests, or a report showing every test skipped, gives exit 2. These runs cannot resolve or prune reviewed findings. A project that writes its own JUnit report or disables JUnit keeps its settings. In that case pyrepnix can observe execution but counts may stay unknown. A passing pytest run with unknown counts cannot clear previous pytest findings. Removing a previously recorded test provider or workspace also blocks baseline updates. If you intentionally retire a suite, review and remove its obsolete baseline entries before checking again. For strict evidence requirements use the report configuration below.

### Verify a custom test run

By default, a successful custom command reports `command passed, test count unknown`. To require evidence, have the runner write a fresh report on every invocation. For example, this configuration runs pytest through a project command.

```toml
[tool.pyrepnix.tests]
command = ["python", "-m", "pytest", "--junitxml=results.xml"]
report = "results.xml"
min-executed = 1
```

The report path is relative to the repository root. Use a dedicated file for each concurrent run and ignore generated files in Git. A runner script at a conventional path can also supply the report. Configuring `report` enables verification with a default minimum of one. Set a higher positive integer to protect against accidentally selecting a small subset.

- A UTF-8 `.xml` file uses JUnit suites and test cases. Nested suites count each case once.
- A UTF-8 `.json` file supplies five nonnegative integer counts, for example `{"collected":12,"passed":10,"failed":0,"errored":0,"skipped":2}`. The four outcomes must add up to `collected`.
- Execution count equals collected minus skipped. Missing, unchanged, stale, malformed or oversized reports (over 32 MiB), all-skipped runs and counts below the minimum give exit 2. Incomplete checks cannot update a baseline. Pyrepnix compares file identity, size and modification time before and after the command. It trusts the runner to write honest results.
- A nonzero command exit or failures or errors in a valid report produce findings, even if the other signal looks successful. Pyrepnix never estimates counts from console output.

Each test result and the overall `summary` include `testEvidence` and `testCounts`. Evidence describes the counts. A valid report can record failures, so a CI gate should also check the exit code and failed and errored totals.

| Evidence | Meaning |
| --- | --- |
| `verified` | Every selected test runner provided counts with at least one executed test and met any minimum. |
| `unknown` | A test command ran without counts, only diagnostics ran, or the selection contained no tests. |
| `incomplete` | A test check was missing, skipped, empty, below its minimum or unable to finish. |

Incomplete evidence takes precedence, followed by unknown. Totals cover only the reports received, with `null` when none supplied counts. A successful unverified command still exits 0. To require a verified pass, use a report and a positive minimum. The text and Markdown summaries show the evidence state and available executed and skipped totals.

### Find test modules that depend on import order

```bash
pyrepnix check tests --isolated-imports --plan
pyrepnix check tests --isolated-imports
pyrepnix check tests --isolated-imports=tests/py
pyrepnix check tests --isolated-imports=tests/test_checkpoint.py
```

The check imports each detected `test*.py` or `*_test.py` test module in its own Python process. It skips the normal suite and prints a one-file command for each failure in the detailed report. Run the command from the project root. Importing executes project code, so use a trusted checkout. Neither audit nor preview imports modules. This diagnostic cannot check test bodies or reproduce every platform difference.

Python runs in isolated mode with UTF-8 enabled. The search path starts with the configured directories followed by the working directory. Both settings are relative to the repository root. The defaults are an empty list and `.`. For a runner that starts in `tests` and exposes `src`, use these settings.

```toml
[tool.pyrepnix.tests]
import-cwd = "tests"
import-path = ["src"]
```

For repositories with independent test folders, give each suite its own table. Paths are relative to the repository root. The most specific matching directory wins. Each suite starts with an empty search list and its own directory as the working directory. It inherits no paths from the global defaults or an enclosing suite. Modules outside those directories continue to use the global settings.

```toml
[tool.pyrepnix.tests.suites."tests/py"]
# The working directory defaults to tests/py.

[tool.pyrepnix.tests.suites."packages/forkboard/tests"]
import-path = ["packages/forkboard"]

[tool.pyrepnix.tests.suites."plans/stories/acceptance"]
import-cwd = "plans/stories/acceptance"
```

A directory target includes its descendants. An empty selection exits 2. The plan lists proposed search roots based on Python imports and local files. Suggestions can include optional imports or paths the module already adds at runtime. They are never applied automatically. Check the suite's actual runner before adding a root.

Each suite's JSON result groups `importFailures` by exception and imported module, including affected files and candidate paths. Use `--details` for individual reproduction commands. A preview with `--history` shows prior failure groups and duration when the selected files and search settings match.

### Run small platform regression checks

A probe runs a project command only when requested. This example exercises a program that prints generated prompts to a strict CP1252 pipe, even on a UTF-8 workstation.

```toml
[[tool.pyrepnix.probes]]
id = "prompt-encoding"
command = ["{python}", "scripts/print_prompt.py"]
cwd = "."
platforms = ["windows", "linux", "macos"]
timeout-seconds = 30
env = { PYTHONIOENCODING = "cp1252:strict" }
```

```bash
pyrepnix check tests --probes --plan
pyrepnix check tests --probes=prompt-encoding
pyrepnix check tests --probes --format json
```

The optional first argument `{python}` selects the same interpreter as isolated imports. The defaults are all three platforms, the repository root and 30 seconds. Environment overrides apply to the child process. Keep secrets out of arguments and command output. Other platforms show as skipped. A nonzero exit produces a finding, while a missing command, unknown ID or timeout gives exit 2. Probes and isolated imports run separately from the suite and cannot update baselines. Audit, preview and ordinary checks never run probes.

### Preview check scope and duration

```bash
pyrepnix check lint --changed --plan
pyrepnix check --format json --output ../previous.json
pyrepnix check --changed --plan --history ../previous.json --format json
```

The plan uses the execution planner and lists providers, scopes, availability, selection reasons and skipped checks. No provider runs. Pass a previous JSON check report with `--history` to see the last recorded duration for the same provider, scope and file-level or full run. Unknown times stay unknown. Parallel checks and shared pytest and coverage runs overlap, so adding the estimates can overstate elapsed time.

If a comment changes `pyproject.toml`, the plan names it as the reason for a full check. The plan's `expandedBy` and the result's `inputs.expandedBy` contain the same paths. Unfamiliar root TOML, INI, CFG, YAML and lock files also widen the run. A member package's configuration affects its own scope under the usual workspace rules.

### Read a JSON check report

The report captures the checked-out Git revision and dirty state before providers start. `repository.dirtyFingerprint` hashes staged changes and the names, modes and contents of modified and untracked files visible to Git. It is null for clean trees or when a complete fingerprint is unavailable. Use the revision and fingerprint together. Treat unavailable Git information as unknown.

`inputs` records category selection, configuration files, baseline, changed paths, base, jobs and the report policy. Each result records `configured`, `available`, `executed`, `incomplete`, `status` (including `skipped`), scope, reason and paths. `command` is the primary replay command. `commands` preserves the actual argument lists for multi-command checks and private temporary reports. Review arguments before sharing reports. `toolVersion` comes from local package metadata or the built-in provider version and stays null when unknown. `testCounts` is null without structured evidence. Built-in pytest collects counts when it can use a private JUnit report.

`summary.durationMs` measures elapsed check time. `environment` records Python, OS, architecture and available GitHub run identifiers. A CI integration can supply `PYREPNIX_CI_QUEUE_MS` and `PYREPNIX_CI_EXECUTION_MS` as nonnegative integers. The report keeps these separate in `environment.ciTiming.queueMs` and `environment.ciTiming.executionMs`. Ordinary checks never request CI data over the network.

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

`pyrepnix check --changed` takes the changed files from git: unstaged, staged and untracked files (not ignored ones). With `pyrepnix check --changed origin/main`, it adds the files changed in `origin/main...HEAD`. File-level tools receive only existing files in the repository inventory. Deletions can still select workspace tests.

- Ruff, Ruff formatter, Black and isort get the changed `.py` and `.pyi` files instead of `.`. Ruff and Ruff formatter also get `--force-exclude` and isort `--filter-files`, so your configured excludes still apply. Bandit gets the changed `.py` source files (not test files). codespell gets every changed file.
- A provider with no matching changed file is `skipped`, with a message saying so.
- pytest runs in `.`, in changed scopes and in workspaces that depend on them directly or indirectly. For example, if `web` requires `client` and `client` requires `core`, editing `core` selects all three test suites. Use `pyrepnix check tests --changed --plan` to see why each was selected. The analysis matches declared package names in the current workspace metadata. It includes optional dependencies and groups regardless of markers. Run a full check for undeclared imports, package renames or removed members.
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

### Explain GitHub Actions timing

Analyze a completed run with an authenticated GitHub CLI, or work offline with saved GitHub Actions jobs API responses. Inside Actions, `--repo` defaults to `GITHUB_REPOSITORY`.

```bash
pyrepnix ci-timing --repo hamilton-sky/pyrepnix --run 49831261571 --compare-previous
pyrepnix ci-timing jobs.json --compare previous.json --format json --output timing.json
pyrepnix ci-timing jobs.json --max-wall-seconds 300
```

The online form reads job pages via `gh api`. The comparison looks through the last 30 completed runs of the same workflow for a previous success on the same event and, outside pull requests, the same branch. The offline form accepts one response or all pages from `gh api --paginate`. Comparisons match job names and list added and removed jobs separately.

- Elapsed time spans the first job's creation through the final job's completion. If a creation timestamp is missing, the start time is used and the queue duration stays unknown. The sum of runner times measures resource use and can exceed elapsed time when jobs overlap.
- Queue time runs from job creation to runner start. Setup includes leading checkout, tool setup, cache and install steps identified by name. Execution starts at the first work step and ends at post-job cleanup. Without step timestamps these phase estimates stay unknown.
- The report shows peak simultaneous runners, the longest measured queue and up to five slowest steps with both timestamps. A runner that finishes when another starts counts only once. Use `--max-wall-seconds N` to exit 1 when elapsed time exceeds a positive integer budget. The report is still written, including `budget.exceeded` in JSON.
- The report identifies the last jobs to finish. For a precise dependency path, include `needs` arrays of upstream job names on all jobs, with `[]` for independent jobs. GitHub's jobs API omits those edges, so the estimated path follows the latest job that finished within five seconds before the next job was created. A timing coincidence alone cannot establish a dependency.

This repository's [CI timing workflow](.github/workflows/timing.yml) publishes a job summary after CI and release runs. It uses the default branch and read-only access. Timing analysis runs separately from the release gate.

## Security and trust

Selecting a plugin imports the installed package and can run its Python code, including during audit and planning. Repository configuration alone cannot select plugins. If a baseline contains plugin findings, explicitly select the same provider to verify their resolution before updating the baseline. Cache records may contain findings and command arguments. Use a private local cache directory.

The explicit `ci-timing --run` option asks GitHub for timing data. `registry sync` can fetch a policy from an explicitly supplied HTTPS source. Both `setup` and `sync` can install tools and run package managers. Use them only on trusted repositories. They ask first unless given `--yes`. Pyrepnix appends configuration sections, while the installer may edit project files. Setup recomputes saved plans before applying them so commands never come from the plan file. It runs tools with argument lists (never a shell) from the project's own virtual environment (`.venv`, `venv`), from `uv run --no-sync`, `poetry run` and similar, or from `PATH`. Running a check still executes project code: pytest or unittest runs your tests (once: when coverage.py is active, the suite runs under coverage and both results come from that run). Some providers you choose may use the network themselves; for example, pip-audit queries PyPI and OSV.

## Development

```bash
uv sync                    # or: pip install -e . jsonschema pytest ruff mypy coverage
uv run pytest
uv run pytest plans/setup-and-fix/acceptance -q
uv run pytest plans/scopes-and-changed/acceptance -q
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pyrepnix check      # pyrepnix checks itself
```

### How the CLI fits together

- [Repository detection](src/pyrepnix/repository/detect.py) discovers configuration and workspaces. [Provider detection](src/pyrepnix/providers/base.py) evaluates project evidence and runner prerequisites for audit, setup and check.
- [Planning](src/pyrepnix/planning.py) selects tasks, scopes and changed files. Both `check --plan` and the [executor](src/pyrepnix/check.py) consume that plan. The executor runs providers, aggregates evidence and decides the exit code.
- [Provider families](src/pyrepnix/providers/catalog.py) register tool definitions. Add parsers under [normalizers](src/pyrepnix/providers/normalizers) and test real tool output plus failure modes. Keep report formatting out of providers.
- [Baseline management](src/pyrepnix/config/baseline.py) determines whether a previous failure was rechecked. [Reporters](src/pyrepnix/reporting) present the same run in different formats.
- [Interactive setup](src/pyrepnix/interactive.py) and [sync](src/pyrepnix/sync.py) both use the [setup planner and installer](src/pyrepnix/setup.py). Keep confirmation, file checks and rollback in the shared application path.

### Compatibility checks

With pyrepnix installed in the active environment, run `python scripts/check_integrity.py` with pytest and Hypothesis installed to reproduce the test and baseline checks. The [compatibility matrix](docs/compatibility.md) checks 60 pinned Python repositories every week and before publication. Run `python scripts/compatibility.py --list` to see the exact commits, or `python scripts/compatibility.py --project django/django` to exercise one checkout.

## Credits

pyrepnix is a port of [RepNix](https://github.com/zakaihamilton/repnix), Copyright (c) 2026 RepNix contributors, released under the MIT License. Its architecture (repository detection → provider catalog → health runner → reporters), the audit and check workflow, the health category model, the finding fingerprint scheme, the baseline format, exit codes, and much of the user-facing wording come from RepNix. The full RepNix license is reproduced in [NOTICE](NOTICE).

## License

[MIT](LICENSE). See [NOTICE](NOTICE) for the RepNix license.
