# pyrepnix

**Keep your Python repositories from missing the guardrails you meant to add.**

pyrepnix is a local-first CLI that inventories the checks already protecting a Python repository, shows the useful gaps without duplicating your tooling, and runs every active check as one report with one exit code.

It is a Python port of [**RepNix**](https://github.com/zakaihamilton/repnix) by the RepNix contributors. RepNix does this for JavaScript and TypeScript repositories. pyrepnix brings the same workflow, health categories, report formats, and baseline model to Python projects, written in Python with no runtime dependencies. See [Credits](#credits).

pyrepnix orchestrates the tools you choose. It does not replace ruff, mypy, pytest, coverage.py, Bandit, pip-audit, or anything else you already run.

## Get started

Requirements: **Python 3.10+**.

```bash
pipx install pyrepnix        # or: uv tool install pyrepnix / pip install pyrepnix
pyrepnix audit               # read-only inventory of what the repository already checks
pyrepnix check               # run every active check
pyrepnix check --details     # findings, locations, and remediation
```

Until the first PyPI release, install from GitHub with `pipx install git+https://github.com/hamilton-sky/pyrepnix`.

## The workflow

```text
audit → setup → check → fix
```

1. **Audit** the repository without modifying it. pyrepnix reads `pyproject.toml` (PEP 621, PEP 735 dependency groups, Poetry, uv, PDM, Hatch), `requirements*.txt`, `setup.cfg`, `tox.ini`, lock files, pre-commit, Makefile, nox, and GitHub Actions workflows to see which tools are installed, configured, and used.
2. **Set up** the recommendations that fit. `pyrepnix setup --plan` previews the dev packages, the install command for your environment manager (`uv add --dev …`, `poetry add --group dev …`, and so on) and the empty `[tool.X]` sections it would add. `pyrepnix setup` applies that plan after you confirm.
3. **Check** all active providers with one command, in parallel, with timeouts. Then run `pyrepnix fix` to run the auto-fixers of the active providers (such as `ruff --fix`) and re-check.

A tool counts as **active** only when the project has it (declared as a dependency, in the project's virtual environment, or a standalone binary such as gitleaks) **and** it is configured, used in the project's automation, or works with zero configuration. A linter that merely happens to be installed on your machine does not count as coverage.

## Commands

| Command | Purpose | Changes files? |
| --- | --- | :---: |
| `pyrepnix audit [--details] [--format text\|json\|markdown]` | See what the repository checks, what is missing, and why it matters. | No |
| `pyrepnix check` | Run all active health checks and get a short result. | No |
| `pyrepnix check <category>` | Run one category, such as `dead-code` or `security`. | No |
| `pyrepnix check --details` | Show findings, locations, remediation, and baseline state. | No |
| `pyrepnix check --format json\|sarif\|github\|markdown` | Machine-readable output, SARIF 2.1.0 for code scanning, GitHub annotations, or AI-ready Markdown. | No |
| `pyrepnix check --only-new --output <file>` | Show only findings that are not in the baseline, written to a file. | Optional file |
| `pyrepnix check --write-baseline` | Record reviewed current findings so CI fails only on new ones. | Yes |
| `pyrepnix check --prune-baseline` | Remove resolved findings from the baseline without absorbing new ones. | Yes |
| `pyrepnix setup --plan [--format json] [--select ids]` | Preview the packages, install command, and `[tool.X]` sections to add. `--select` plans the listed provider ids instead of the baseline. | No |
| `pyrepnix setup [--yes]` | Show the plan, ask `Apply this plan? [y/N]`, append the sections to `pyproject.toml`, and run the install command. Off a terminal it needs `--yes`. | Yes |
| `pyrepnix setup --apply-plan <file> [--yes]` | Apply a plan saved with `setup --plan --format json`, only if the repository still matches it. | Yes |
| `pyrepnix fix [category] [--no-check]` | Run the active providers' auto-fixers, then re-check the fixed categories. | Yes |
| `pyrepnix categories` | List the health categories. | No |

Use `-C <path>` to point at another repository.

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
| `tests` | Tests | pytest, unittest (standard library, when pytest is not used) |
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
| `package-health` | What PyPI consumers get | validate-pyproject, twine check |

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

## Baselines for gradual adoption

Review `pyrepnix check --details`, then run `pyrepnix check --write-baseline`. Findings are then classified as new, existing, or resolved, and only new findings fail. Check errors and missing required categories are never hidden by a baseline. Fingerprints ignore message wording, so a reworded finding at the same place still matches.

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
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pyrepnix check      # pyrepnix checks itself
```

## Roadmap

- Monorepo and workspace scopes (uv workspaces), and `--changed` to check only what changed.

## Credits

pyrepnix is a port of [RepNix](https://github.com/zakaihamilton/repnix), Copyright (c) 2026 RepNix contributors, released under the MIT License. Its architecture (repository detection → provider catalog → health runner → reporters), the audit and check workflow, the health category model, the finding fingerprint scheme, the baseline format, exit codes, and much of the user-facing wording come from RepNix. The full RepNix license is reproduced in [NOTICE](NOTICE).

## License

[MIT](LICENSE). See [NOTICE](NOTICE) for the RepNix license.
