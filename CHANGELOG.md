# Changelog

## Unreleased

Gaps found by running 0.1.0 on real repositories:

- New `unittest` provider for the `tests` category: a standard-library suite (`python -m unittest discover`, or test files that import `unittest`) now counts as tests when pytest is not used, and failures are reported per test. Start directories are taken from the project's own `unittest discover -s ...` invocations.
- Ruff lints the paths the project's automation lints (`ruff check src tests` in CI), instead of every folder in the repository; a pre-commit hook or a bare `ruff check` still means the whole repository. `pyrepnix fix` uses the same paths.
- When pytest and coverage.py are both active, `check` runs the test suite once under coverage and reports both results from that run, instead of running it twice.

## 0.1.0 (unreleased)

- First release: `pyrepnix audit`, `pyrepnix check`, and `pyrepnix categories` for Python repositories.
- 27 built-in providers across 17 health categories, with console, JSON, SARIF, GitHub annotation, and Markdown output.
- Optional `[tool.pyrepnix]` configuration and a reviewed-findings baseline.
- `pyrepnix setup`: preview a plan (`--plan`, text or `--format json`, `--select ids`), apply it after confirmation (`--yes` off a terminal) by appending `[tool.X]` sections to `pyproject.toml` and running the environment manager's install command, or apply a saved plan with `--apply-plan <file>` only when the repository still matches it.
- `pyrepnix fix [category] [--no-check]`: run the active providers' auto-fixers, then re-check the fixed categories.
