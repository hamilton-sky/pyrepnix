# Changelog

## 0.1.0 (unreleased)

- First release: `pyrepnix audit`, `pyrepnix check`, and `pyrepnix categories` for Python repositories.
- 27 built-in providers across 17 health categories, with console, JSON, SARIF, GitHub annotation, and Markdown output.
- Optional `[tool.pyrepnix]` configuration and a reviewed-findings baseline.
- `pyrepnix setup`: preview a plan (`--plan`, text or `--format json`, `--select ids`), apply it after confirmation (`--yes` off a terminal) by appending `[tool.X]` sections to `pyproject.toml` and running the environment manager's install command, or apply a saved plan with `--apply-plan <file>` only when the repository still matches it.
- `pyrepnix fix [category] [--no-check]`: run the active providers' auto-fixers, then re-check the fixed categories.
- Workspace scopes: `pyrepnix audit` lists the root and the members of a uv workspace (or nested packages up to depth 3); `check` runs pytest once per scope, names the scope on results and findings, and `[tool.pyrepnix.scopes."<path>"]` overrides category modes per scope.
- `pyrepnix check --changed [BASE]`: give file-level providers only the files changed in git (also since `BASE`), skip those with none, run pytest only in affected scopes, and leave whole-program providers and baselines alone.
