# Changelog

## 0.1.0 (unreleased)

- First release: `pyrepnix audit`, `pyrepnix check`, and `pyrepnix categories` for Python repositories.
- 27 built-in providers across 17 health categories, with console, JSON, SARIF, GitHub annotation, and Markdown output.
- Optional `[tool.pyrepnix]` configuration and a reviewed-findings baseline.
- `pyrepnix setup`: preview a plan (`--plan`, text or `--format json`, `--select ids`), apply it after confirmation (`--yes` off a terminal) by appending `[tool.X]` sections to `pyproject.toml` and running the environment manager's install command, or apply a saved plan with `--apply-plan <file>` only when the repository still matches it.
- `pyrepnix fix [category] [--no-check]`: run the active providers' auto-fixers, then re-check the fixed categories.
