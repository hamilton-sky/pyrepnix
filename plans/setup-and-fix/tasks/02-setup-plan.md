# Add `pyrepnix setup --plan`: build and print the setup plan

Type: task
Status: resolved
Blocked by: —
Test first: yes
Level: 2
Story: setup
Acceptance: python -m pytest plans/setup-and-fix/acceptance/test_story_1_preview_a_setup_plan.py -q
Touches: src/pyrepnix/repository/toml.py, src/pyrepnix/setup.py, src/pyrepnix/reporting/reporters.py, src/pyrepnix/cli.py, tests/test_setup.py

Add `loads_toml(text: str) -> dict[str, Any]` to `src/pyrepnix/repository/toml.py`, next to `load_toml`, using the module's own `tomllib` (which is `tomli` on Python 3.10), so `setup.py` never imports `tomllib` itself and strict mypy stays clean. `load_toml` and `TOMLDecodeError` stay as they are.

New `src/pyrepnix/setup.py` with a `SetupPlan` dataclass and `build_plan(ctx, config, select)`. Without `select`, the candidates are the providers of `run_audit(ctx, config).recommendations` with priority `baseline`; with `select`, the listed provider ids (unknown id → raise an error the CLI turns into exit 2 listing valid ids). For each candidate use `detect(...)` from `src/pyrepnix/providers/base.py`: skip active ones; add `packages[0]` when not installed (dedupe, keep order); add a section `[tool.<tool_sections[0]>]` (empty table) when the provider is not `zero_config`, is not configured or used, has `tool_sections` and has no `configured_check` and is not `import-linter`; otherwise turn what it needs into a `manual` line (binary-only tools, project-specific config, providers that do not apply). Build the install argv per `ctx.env_manager` (spec.md § Story 1; Hatch and pip without `ctx.venv_bin` give `install.manual` instead). Conflicts: the pair table black↔ruff-format, mypy↔pyright, flake8↔ruff (both a candidate, or one candidate and the other active); a `pyproject.toml` that does not parse (`ctx.diagnostics`); a section whose append would not parse or would change existing values (validate by parsing old text + appended text with `loads_toml` and comparing). Record SHA-256 of `pyproject.toml` and each env-manager file present (`files`). `to_dict()` follows spec.md § Interfaces exactly.

Add `render_setup_plan(plan, paint)` to `src/pyrepnix/reporting/reporters.py` (text; `Nothing left to add.` when empty) and the `setup` subparser with `--plan`, `--format text|json`, `--select` to `src/pyrepnix/cli.py`. Until ticket 03 lands, `setup` without `--plan` prints a one-line message asking for `--plan` and exits 2; ticket 03 replaces that branch.

## Not in this ticket

- Writing files or running the installer (ticket 03), `--yes`, `--apply-plan` (ticket 04).
- Changing `load_toml` or its callers in `src/pyrepnix/repository/detect.py` and `src/pyrepnix/config/settings.py`.
- Changing `install_hint` in `src/pyrepnix/providers/base.py`; audit's prose hints stay as they are.

## Done when

- `tests/test_setup.py` (new) proves: default plan on the `repo` fixture lists mypy/pip-audit packages and `[tool.mypy]`, `[tool.ruff.format]` sections; `ruff` appears once; install argv for uv, poetry, pdm, pipenv, pip-with-venv, and `manual` for hatch and pip-without-venv; `--select` with an unknown id exits 2; `--select black` with Ruff formatter active gives a conflict; an inline table (`[tool]` then `ruff = { line-length = 1 }`) makes the `[tool.ruff.format]` append a conflict; a fully set up repo gives `nothingToAdd: true`; the repository files are byte-identical after `--plan`; `loads_toml` parses a string and raises `TOMLDecodeError` on invalid text. `python -m pytest tests/test_setup.py -q` passes.
- `python -m pyrepnix setup --plan --format json` on pyrepnix itself prints a plan object with `"kind": "pyrepnix-setup-plan"` and exits 0.

```check
$ python -m pytest tests/test_setup.py -q
prints passed
$ python -m pyrepnix setup --plan --format json
prints "kind": "pyrepnix-setup-plan"
```

## Reference

- spec.md § Story 1, § Interfaces, § Decisions
- `src/pyrepnix/audit.py` (`run_audit`, `AuditReport.recommendations`), `src/pyrepnix/providers/catalog.py` (`PROVIDERS_BY_ID`), `src/pyrepnix/repository/toml.py`

## Answer

**Built**: `loads_toml` in `src/pyrepnix/repository/toml.py`; new `src/pyrepnix/setup.py` (`SetupPlan`, `SetupError`, `build_plan`); `render_setup_plan` in `src/pyrepnix/reporting/reporters.py`; `setup` subparser (`--plan`, `--format`, `--select`) and branch in `src/pyrepnix/cli.py`; `tests/test_setup.py` (20 tests, committed first as 818ffea and failing on the missing `loads_toml`).

**Proof**:
- `python -m pytest tests/test_setup.py -q` printed `20 passed`.
- `python -m pyrepnix setup --plan --format json` printed `"kind": "pyrepnix-setup-plan"`, exit 0.
- Also run: acceptance `test_story_1_preview_a_setup_plan.py` `18 passed`; `python -m pytest -q tests` `65 passed`; `ruff check .`, `ruff format --check .`, `mypy` clean.

**Decisions**: `providers` lists the planned (non-active) candidates, including ones that only give a manual step. Binary-only and not-applicable providers add a manual line and no package. Providers needing project config (`configured_check`, import-linter, no `tool_sections`) add their package when missing plus a manual line with the audit's reason. `files` always has `pyproject.toml` (null when missing) plus env-manager files that exist. pip with a venv uses `python -m pip install` as the argv. `--format` without `--plan` is an argparse error (exit 2). Parse failures of `pyproject.toml` produce a conflict with empty `providers`.

**Shortcuts taken**: none.

**For later tickets**: ticket 03 owns the `# Added by pyrepnix setup` comment; `_section_conflict` validates old text + blank line + section text, so the appender should write the same shape. The `setup` branch without `--plan` in `cli.py` prints "`setup` needs --plan for now." and exits 2; replace it. `SetupPlan.install_argv` starts with `python` for pip, which must be resolved to the project's venv interpreter when run.
