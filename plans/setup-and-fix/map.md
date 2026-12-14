# Map: setup-and-fix

## Destination

pyrepnix has two new commands. `pyrepnix setup` turns audit's baseline recommendations (or `--select`ed providers) into a plan of dev packages, the install command for the repository's environment manager, and empty `[tool.X]` sections; it previews it (`--plan`, text or JSON), applies it after confirmation by appending to `pyproject.toml` and running the installer, and applies a saved JSON plan only when the repository still matches it. `pyrepnix fix` runs the active providers' auto-fixers and then re-checks the fixed categories. Tests, README and CHANGELOG cover both; pyrepnix still has zero runtime dependencies.

**The bar.** `python -m pytest` and `pyrepnix check` both exit 0 on pyrepnix itself; on a fixture repo `pyrepnix setup --plan --format json` prints a plan, `pyrepnix setup --yes` applies it, and a second `--plan` reports `"nothingToAdd": true` (proved by `python -m pytest tests/test_setup_apply.py -q -k round_trip`). Ticket 06 runs exactly that and nothing more.

## How to work this

- See what is ready: `python3 scripts/flow-status.py setup-and-fix`. Take the lowest numbered READY ticket.
- Claim: set `Status: claimed` in the ticket and save before starting.
- Resolve: write the result under `## Answer`, set `Status: resolved`, then add one line to
  Decisions so far below.
- See the graph: `python3 scripts/flow-status.py setup-and-fix --mermaid` (coloured by status, drawn on demand).
- Commands live in `commands.md` (frozen). Lessons live in `learnings.md` (append only).
- Status lives only in the ticket files. This map never repeats it.

## Decisions so far

- plan — Hatch has no command that adds a dependency; its `dep` subcommands are hash, lock, show and sync (docs: https://hatch.pypa.io/dev/cli/reference/), so Hatch gets a manual install step.
- plan — uv `uv add --dev`, Poetry `poetry add --group dev`, PDM `pdm add -dG dev` match the official docs (docs: https://docs.astral.sh/uv/concepts/projects/dependencies/, https://python-poetry.org/docs/managing-dependencies/, https://pdm-project.org/latest/usage/dependency/; read by a scout). `pipenv install --dev` is kept from the existing `install_hint` in `src/pyrepnix/providers/base.py`; not re-verified online.
- plan — The flow runs commands.md lines with `bash -c` (feature_flow/infra/proc.py `shell`), so `&&` in Lint works.
- plan — `ruff check --fix` exits 0 when no violations remain or all were fixed, 1 when violations remain, 2 on abnormal termination (docs: https://docs.astral.sh/ruff/linter/ § Exit codes), so the Ruff fixer accepts 0 and 1.
- plan — `ruff format` exits 0 on success whether or not files changed, 2 on abnormal termination; `ruff format <path>` formats a directory (docs: https://docs.astral.sh/ruff/formatter/ § Exit codes), so the Ruff formatter fixer is `format .` and accepts 0.
- plan — Black reformats files in place with `black {source_file_or_directory}` and exits 0 unless an internal error (123) or a CLI option says otherwise (docs: https://black.readthedocs.io/en/stable/usage_and_configuration/the_basics.html), so the Black fixer is `.` and accepts 0.
- plan — `isort .` sorts every Python file under the folder in place (docs: https://isort.readthedocs.io/en/latest/quick_start/2.-cli.html); the page names no exit codes, so only 0 is accepted.
- plan — codespell's exit codes are `EX_OK=0`, `EX_USAGE=64`, `EX_DATAERR=65`, `EX_CONFIG=78`; `main` returns 65 when `bad_count` is non-zero, and with `-w` a fixed word is not counted, only an uncorrected one (source: codespell 2.4.3 `codespell_lib/_codespell.py`, installed here; mirror: https://cobalt.googlesource.com/codespell/+/refs/heads/main/codespell_lib/_codespell.py). So the codespell fixer accepts 0 and 65; exit 1 is not a codespell code (it is Python's uncaught-exception exit) and counts as a fixer failure. The `finding_codes=(1, 65)` on codespell's check in `src/pyrepnix/providers/catalog.py` is the check path and stays.
- plan — Text TOML parsing for setup's append validation goes through a new `loads_toml` in `src/pyrepnix/repository/toml.py` (which already owns the 3.11 `tomllib` / 3.10 `tomli` switch), not a second fallback in `setup.py`.

## Open questions

- none
01 — `fix` command built: Provider.fixer/fixer_ok, `run_fix` in fix.py, plan_tasks/run_check accept a collection of categories.
02 — `setup --plan` built: `build_plan`/`SetupPlan` in setup.py, `loads_toml`, `render_setup_plan`; conflicts include pyproject parse errors and invalid appends.
03 — `setup`/`--yes` applies: `apply_plan` validates everything before any write, atomic append of marked sections, then installer; exit 0/1/2.
04 — `setup --apply-plan FILE`: `load_saved_plan` validates the file, hashes allowed files, recomputes with `build_plan` and requires equal `to_dict()`; only the recomputed plan reaches `apply_plan`.
04 — review round 1 fixes: a new pyproject.toml gets the umask mode, conflicts are checked before nothing-to-add, an empty `--select` is a usage error.
05 — README commands/workflow/security/roadmap and CHANGELOG document setup and fix.
06 — the bar ran on pyrepnix itself: pytest, pyrepnix check and the round trip all exit 0.
07 — `apply_plan` prints `Done.` at the end of a successful apply.
