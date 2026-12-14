# setup-and-fix — Spec

## Problem

`pyrepnix audit` tells a Python developer which health categories are missing and which tool would cover each, but they still have to install every tool by hand, with the right command for their environment manager, and add each `[tool.X]` section to `pyproject.toml` themselves. When a check finds formatting or lint issues that the tools can fix on their own, they have to know and run each tool's fix command. RepNix (the JavaScript original) has `setup` and `fix`; pyrepnix should too. Both are already on the README roadmap.

## Goal and the bar

Two new commands. `pyrepnix setup` previews (`--plan`, optionally as JSON) and, after confirmation, applies the recommended tools: it appends the missing `[tool.X]` sections to `pyproject.toml` (never rewriting what is there) and runs the install command of the repository's environment manager. A saved JSON plan can be applied later with `--apply-plan`, which first proves the files it was made from have not changed. `pyrepnix fix` runs each active provider's auto-fixer, then re-runs `check` for the fixed categories and exits with check's exit code. pyrepnix keeps zero runtime dependencies.

**The bar:** `python -m pytest` and `pyrepnix check` both exit 0 on pyrepnix itself; on a fixture repo `pyrepnix setup --plan --format json` prints a plan, `pyrepnix setup --yes` applies it, and a second `--plan` reports nothing left to add (`"nothingToAdd": true`).

## Stories

### Story 1: Preview a setup plan

**As a** developer, **I want** `pyrepnix setup --plan` to show me what setup would change, **so that** I can decide before anything is touched.

- [ ] `pyrepnix setup --plan` prints, in text, the packages to install, the install command (or the manual step), the `[tool.X]` sections to add, manual steps and conflicts, and exits 0. No file in the repository changes.
- [ ] `pyrepnix setup --plan --format json` prints one JSON object with `"kind": "pyrepnix-setup-plan"` and `"schemaVersion": 1` and the keys listed under Interfaces.
- [ ] With no `--select`, the plan covers the audit recommendations whose priority is `baseline` (mypy, ruff, ruff-format, pytest, pip-audit when missing). A provider that is already active contributes nothing.
- [ ] `--select black,codespell` plans exactly those provider ids; an unknown id exits 2 and names the valid ids on stderr.
- [ ] A package shared by two providers (ruff and ruff-format both need `ruff`) appears once. The install command matches the environment manager: `uv add --dev …`, `poetry add --group dev …`, `pdm add -dG dev …`, `pipenv install --dev …`, `python -m pip install …` (pip, only when the project has a virtual environment). For Hatch, and for pip without a project virtual environment, `install.argv` is null and `install.manual` says what to do.
- [ ] When nothing is left to add, the text output says `Nothing left to add.` and the JSON has `"nothingToAdd": true`.

### Story 2: Apply a setup plan

**As a** developer, **I want** `pyrepnix setup` to apply the plan only after I confirm, **so that** tools get added without surprises.

- [ ] On a terminal, `pyrepnix setup` prints the plan and asks `Apply this plan? [y/N]`; `y` or `yes` (any case) applies it, anything else (including end of input) changes nothing and exits 1.
- [ ] When standard input is not a terminal, `pyrepnix setup` without `--yes` changes nothing, says to pass `--yes`, and exits 2. With `--yes` it applies without asking.
- [ ] Applying appends the planned sections to the end of `pyproject.toml` under a `# Added by pyrepnix setup` comment; every byte that was in the file before stays, in place, as the start of the new file. An existing `[tool.X]` section is never rewritten or duplicated.
- [ ] After appending, it runs the install command (the argv from the plan, with its first word resolved in the project's virtual environment first, then PATH; for pip only the project's virtual environment's `python`) and exits 0 when it succeeds. A failing install exits 2 and shows its output.
- [ ] A plan with conflicts, an installer that cannot be found, or an append that would not parse as TOML or would change an existing value is refused with exit 2 before any file is written.
- [ ] A plan with nothing to add prints `Nothing left to add.` and exits 0 without prompting.
- [ ] Round trip: on a uv fixture repo whose fake `uv` creates the installed tools' executables in `.venv/bin`, `setup --plan --format json` lists packages and sections, `setup --yes` exits 0, and a second `setup --plan --format json` reports `"nothingToAdd": true`.

### Story 3: Apply a saved plan

**As a** developer or CI job, **I want** to review a plan file and apply exactly that plan later, **so that** what runs is what was reviewed.

- [ ] `pyrepnix setup --plan --format json > plan.json` then `pyrepnix setup --apply-plan plan.json --yes` applies it and exits 0.
- [ ] If `pyproject.toml` (or an environment-manager file the plan recorded) changed after the plan was made, `--apply-plan` changes nothing, names the changed file and exits 2.
- [ ] A file that is missing, not JSON, not a pyrepnix setup plan, of another schema version, or made for another repository root, exits 2 and changes nothing.
- [ ] The commands run come from the plan recomputed now, never from the file: if the recomputed plan differs from the saved one (for example a tool was installed in between), it exits 2 and changes nothing.
- [ ] The confirmation rules of Story 2 apply (`--yes` off a terminal).

### Story 4: Fix and re-check

**As a** developer, **I want** `pyrepnix fix` to run the fixers I already use and then re-check, **so that** one command fixes what can be fixed and tells me what is left.

- [ ] `pyrepnix fix` runs the fixer of every active provider that has one, one at a time, in this order: Ruff `check --fix .`, isort `.`, Ruff formatter `format .`, Black `.`, codespell `-w`. It prints one line per fixer.
- [ ] It then runs `check` for the categories of the fixers that ran (one report, as `check` prints it) and exits with check's exit code.
- [ ] `pyrepnix fix <category>` runs only the fixers of that category and re-checks only it. A category with no active fixer prints `Nothing to fix.` and exits 0.
- [ ] `--no-check` skips the re-check and exits 0 when every fixer ran.
- [ ] A fixer that cannot start, times out, or exits with a code outside its accepted codes (Ruff check: 0 or 1; codespell: 0 or 65; the others: 0) is reported and makes the exit code 2.
- [ ] Inactive providers (not installed, not configured, disabled, or their category `off`) are never run.

## Scope

In: `pyrepnix setup` (`--plan`, `--format text|json`, `--select`, `--yes`, `--apply-plan`), `pyrepnix fix [category] [--no-check]`, an optional fixer on providers, `check` accepting several categories internally, tests, the README (commands table, workflow, security and trust, roadmap) and CHANGELOG.

Not in scope: an interactive picker (`--select` is the only way to choose), editing CI workflows, a sync command across repositories, workspaces and monorepos, `--changed`. Rewriting or merging existing TOML content (setup only appends). Writing tool options into the new sections (they are added empty; the user tunes them).

## Happy path

1. `pyrepnix setup --plan` → audit runs, baseline recommendations are turned into packages and sections → the plan is printed, nothing changes.
2. `pyrepnix setup` on a terminal → plan printed, `Apply this plan? [y/N]` → `y` → sections appended, `uv add --dev mypy pip-audit` runs → `Done.` exit 0.
3. `pyrepnix setup --plan` again → `Nothing left to add.`
4. `pyrepnix fix` → `ruff check --fix .`, `ruff format .` run → check report for lint and format → exit 0.

## Edge cases

| Trigger | Expected behaviour | Handled in ticket |
|---|---|---|
| `pyproject.toml` does not parse | plan lists a conflict; apply exits 2 | 02, 03 |
| `tool.ruff` defined as an inline table (`ruff = { … }`), so appending `[tool.ruff.format]` is invalid TOML | plan lists a conflict for that section; apply exits 2, file untouched | 02, 03 |
| No `pyproject.toml` | the sections are written to a new `pyproject.toml` | 03 |
| File does not end with a newline | a newline is added before the appended block; the old bytes stay | 03 |
| Black selected while Ruff formatter is active (or mypy with Pyright, Flake8 with Ruff) | conflict naming both providers | 02 |
| A binary-only provider selected (gitleaks, actionlint) | manual step with its docs link, no package | 02 |
| A provider that needs project-specific config (coverage minimum, Hypothesis tests, license lists, import-linter contracts) | manual step with the audit's reason; no section | 02 |
| Hatch, or pip with no project virtual environment | `install.argv` null, `install.manual` set; apply appends sections, prints the manual step, exits 0 | 02, 03 |
| Installer not found | exit 2 before writing anything | 03 |
| Install command fails | exit 2 with its output; the appended sections stay and the message says so | 03 |
| Plan file edited to carry another command | ignored: commands come from the recomputed plan, which must match | 04 |
| Not a Python repository | setup and fix exit 2 like `check` | 02, 01 |
| `fix` on a category with no fixer | `Nothing to fix.` exit 0 | 01 |

## Design

```text
 setup --plan ─► detect_repository ─► run_audit ─► build_plan(select)
                                                     │ SetupPlan
                              render text / JSON ◄───┤
 setup [--yes] ─► build_plan ─► confirm ─► check installer, validate append
                                             │ ok           │ bad → exit 2
                                             ▼
                               append sections (atomic) ─► run install argv
 setup --apply-plan f ─► read f ─► hashes match? ─► build_plan(f.select)
                          │ no → exit 2      equal to f? ─► confirm ─► apply
 fix [cat] ─► active providers with a fixer ─► run fixers in FIX_ORDER
            ─► run_check(only={fixed categories}) ─► exit code
```

New modules `src/pyrepnix/setup.py` (plan, apply, plan file) and `src/pyrepnix/fix.py`. `Provider` gains `fixer` and `fixer_ok`. `repository/toml.py` gains `loads_toml(text)` for validating the appended text. `check.plan_tasks`/`run_check` accept a set of categories for `only`. Installs and fixers run through the existing `runners.command.run_command` (argv, no shell, stdin closed, `execution.timeout-seconds`).

### Decisions

- **TOML writing** — options: append plain text sections and verify with the stdlib parser (`tomllib`, or `tomli` on 3.10, already a dependency); add a TOML writer library such as tomlkit. Chosen: append plain text. Why: keeps zero runtime dependencies, and since setup never edits existing content a writer brings nothing; parsing the combined text before writing catches the cases where appending would be invalid. (Brief's Unsure line, kept.)
- **Content of new sections** — options: empty tables; tables with suggested options. Chosen: empty tables under a `# Added by pyrepnix setup` comment. Why: an empty `[tool.mypy]` or `[tool.ruff.format]` is enough for pyrepnix to count the tool as configured, and it does not impose choices on the project. Overrule if you want defaults written.
- **Which providers get a section** — a provider gets one only when it is not zero-config, is not already configured or used, has a `tool_sections` entry, and needs nothing project-specific. Others become manual steps.
- **Conflicts block apply** — options: report and apply anyway; refuse. Chosen: refuse with exit 2 and let the user change `--select`. Why: predictable and safe; a default baseline plan rarely has any. Conflict pairs are an explicit table: black↔ruff-format, mypy↔pyright, flake8↔ruff.
- **Hatch** — Hatch has no command that adds a dependency (its `dep` commands are hash, lock, show, sync), so the plan gives a manual step instead of an argv. Options: manual step; edit `[tool.hatch.envs.*]` ourselves. Chosen: manual step, because editing existing tables breaks "never rewrites".
- **pip** — options: run the pip of the interpreter running pyrepnix; run only the project's virtual-environment `python -m pip`. Chosen: only the project's venv; without one it is a manual step. Why: installing into pyrepnix's own interpreter would not make the tool count for the project, and could change a system Python.
- **Decline exit code** — declining the prompt exits 1 (nothing applied, not an error); refusing for lack of `--yes` exits 2 like other usage errors.
- **Saved plans are not trusted** — `--apply-plan` recomputes the plan from the repository with the saved `select` and applies the recomputed one only if it equals the saved one; the argv in the file is never run.
- **Files hashed** — `pyproject.toml` and each environment-manager file present (`uv.lock`, `poetry.lock`, `pdm.lock`, `Pipfile`, `Pipfile.lock`, `hatch.toml`), as SHA-256; a missing file is recorded as null.
- **Fixer order** — options: catalog order (ruff, ruff-format, black, isort, codespell); code fixers before formatters. Chosen: `ruff`, `isort`, `ruff-format`, `black`, `codespell`, so a formatter always has the last word over import sorting.
- **Fixer exit codes** — options: reuse each provider's check `finding_codes` as the fixer's accepted codes; give fixers their own `fixer_ok` from each tool's docs. Chosen: `fixer_ok`, because a fix run and a check run exit differently (codespell's check accepts 1 and 65 as findings, but codespell never exits 1 by design, so a fixer exit 1 is a crash). Sources in map.md § Decisions so far.
- **Text TOML parsing** — options: add `loads_toml(text)` to `src/pyrepnix/repository/toml.py`; repeat the 3.11/3.10 `tomllib`/`tomli` switch in `setup.py`. Chosen: `loads_toml`, so one module owns the switch and strict mypy needs no new ignore.
- **`fix` is level 3** — it changes `plan_tasks`/`run_check` behind `pyrepnix check`, the project's gate, and it rewrites user files in place, so ticket 01 gets the boundary review.
- **Re-check scope** — options: loop `run_check` per category and merge exit codes; let `only` take a set. Chosen: a set, so one report and one exit code come out of the existing code path.
- **Install timeout** — the existing `execution.timeout-seconds` (default 300) is used for installs and fixers; no new setting.
- **Story `setup` is strict** (tickets 02–04): it writes the user's `pyproject.toml`, runs install commands and reads an untrusted plan file, so it gets a pair of reviewers.

## Interfaces

CLI (all under `pyrepnix [-C path] [--no-color]`):

- `setup --plan [--format text|json] [--select ids]` — read-only; exit 0, or 2 on an unknown id, invalid configuration or a non-Python directory.
- `setup [--select ids] [--yes]` — apply; exit 0 applied or nothing to add, 1 declined, 2 refused or failed.
- `setup --apply-plan FILE [--yes]` — exit as above. `--apply-plan` cannot be combined with `--plan` or `--select` (argparse error, exit 2). `--format` is only accepted with `--plan`.
- `fix [category] [--no-check]` — exit = check's exit code; 0 with `--no-check`; 2 when a fixer failed.

Plan JSON (`setup --plan --format json`):

```json
{
  "schemaVersion": 1,
  "kind": "pyrepnix-setup-plan",
  "root": "/abs/path",
  "envManager": "uv",
  "select": null,
  "providers": ["mypy", "pip-audit"],
  "packages": ["mypy", "pip-audit"],
  "install": {"argv": ["uv", "add", "--dev", "mypy", "pip-audit"], "manual": null},
  "sections": [{"provider": "mypy", "table": "tool.mypy", "text": "[tool.mypy]\n"}],
  "manual": ["..."],
  "conflicts": [{"providers": ["black", "ruff-format"], "reason": "..."}],
  "files": {"pyproject.toml": "<sha256 hex>", "uv.lock": "<sha256 hex>"},
  "nothingToAdd": false
}
```

`nothingToAdd` is true when `packages` and `sections` are both empty. `install` is `{"argv": null, "manual": null}` when there is nothing to install.

Python entry points: `pyrepnix.cli.main(argv) -> int` (what tests call); `pyrepnix.setup.build_plan(ctx, config, select: list[str] | None) -> SetupPlan` with `.to_dict()`; `pyrepnix.fix.run_fix(ctx, config, category: str | None, check: bool)`; `pyrepnix.check.run_check(ctx, config, only: str | Collection[str] | None)`.

A package counts as present, so it leaves the plan, when audit's detection says the provider is installed: declared in project metadata, or its executable is in the project's virtual environment (`.venv/bin`). A fake installer in tests therefore proves an install by creating executables in `.venv/bin`.

Acceptance tests live in `plans/setup-and-fix/acceptance/`. They are outside `tests/`, so `tests/conftest.py`'s `repo` fixture is not loaded there (copy the fixture into a `conftest.py` in that folder), and `ruff check .` and `ruff format --check .` lint them with the `S` rules on (the per-file ignore covers only `tests/**`). Prompts are tested by replacing `sys.stdin` with an object whose `isatty()` returns True.

## Migration and compatibility

Additive. `run_check`'s `only` still accepts one category string. Existing commands, output and exit codes do not change. The README's "installs nothing" sentence becomes "installs nothing unless you run `setup`".

## Risks

- Appending corrupts `pyproject.toml` — parse the combined text and compare it with the old parse before writing; write through a temporary file and `os.replace`; refuse otherwise.
- A saved plan file used to run an arbitrary command — the argv is recomputed, never read from the file.
- Installers that prompt — stdin is closed (`run_command` uses DEVNULL), so they fail instead of hanging, and the timeout bounds them.
- Coverage — `pyrepnix check` on pyrepnix runs coverage with `fail_under = 80`; new modules need tests that reach the apply and failure paths.
