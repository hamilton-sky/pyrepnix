# Changelog

## 1.4.0 (2026-12-30)

- Publish immutable organization policy versions to a central shared directory and distribute them via a shared folder or static HTTPS hosting.
- Synchronize explicit versions with a trusted SHA256 and validate identity before installation. Audit, explain, check and fleet comparisons revalidate the local pin without an implicit download.
- List observed local versions and roll back by selecting a previous trusted reference.

## 1.3.0 (2026-12-30)

- Export a VS Code process task and problem matcher with `pyrepnix editor vscode`. Use `check --format editor` for one-line diagnostics with locations, severity and messages.
- Generate a standalone offline HTML report with expandable checks grouped by scope, finding details, remediation and print styles. Incomplete results stay visible when filtering existing findings.
- Handle reused jobs in partial GitHub Actions reruns. Preserve measured execution times and mark unavailable queue times as unknown.

## 1.2.0 (2026-12-30)

- Select changed files and affected workspace tests with `check --incremental`. Dirty, incomplete and preview runs cannot advance the clean Git checkpoint.
- Extend opt-in result reuse to complexity, duplicate blocks and import cycles. Selected source contents, membership and relevant thresholds invalidate the cache.
- Snapshot sensitive environment values once per report to reduce repeated redaction work.

## 1.1.0 (2026-12-30)

- Expand the read-only release gate from six to 60 pinned Python repositories. Check repository detection, active providers, workspace scopes, execution plans, setup previews and checkout cleanliness.
- List revisions offline or select individual repositories. Run up to four checks concurrently, retry transient fetch failures and report every failed project.
- These checks exercise PyRepnix against real source trees without installing their dependencies or executing their tests.

## 1.0.1 (2026-12-30)

- Verify scoped pytest execution against observed test paths, including Hypothesis checks under strict verification.
- Prevent organization policies from reactivating disabled plugin categories and validate provider and license lists before execution.
- Detect deleted project files and invalidated setup tables after an installer exits successfully. Use the existing recovery path.
- Report malformed process inputs and invalid timeout values without starting a child or raising an uncaught exception.

## 1.0.0 (2026-12-30)

- Use the supported Python API for audits, execution plans and checks. Results include the CLI exit code and redacted JSON report.
- Build providers against plugin API 1. Existing unversioned providers still load when explicitly selected.
- Export ten bundled Draft 2020-12 JSON Schemas with `pyrepnix schema NAME`. Read the [1.x compatibility and migration guide](https://github.com/hamilton-sky/pyrepnix/blob/v1.0.0/docs/migration.md) before upgrading.
- Reject malformed project metadata during checks, ambiguous baseline entries and unsupported history report versions. Exercise the public API and a separately installed plugin from the release wheel before publishing.

## 0.10.0 (2026-12-30)

- Run project-owned Playwright suites for interactions, visual regression and runtime accessibility. Skipped suites or missing browser evidence cannot pass.
- Set per-benchmark mean and p95 budgets. Percentiles require raw timing samples.
- Compare repositories against a shared TOML policy and enforce stricter limits in checks. Reports identify the policy and partial checks cannot certify broader requirements.

## 0.9.0 (2026-12-30)

- Select Checkov and Trivy for local infrastructure configuration checks. Missing requested tools and unusable reports make checks incomplete.
- Run Django deployment and migration checks or inspect literal Flask and FastAPI routes with `check framework`.
- Detect complex functions, repeated Python statements and local import cycles with opt-in static checks.
- Explore recommendations and preview changes from the interactive setup prompt with `gaps`, `why ID` and `preview ID`.

## 0.8.0 (2026-12-30)

- Verify required member lint, formatting, typing and test coverage. Exit 2 when execution evidence is missing. Add `check --strict` and branch and changed-line coverage budgets.
- Inspect workspace roles, recommendations, local dependencies and version conflicts with `audit --scopes`, `explain`, `graph` and `check monorepo`.
- Recover setup transactions, preview GitHub Actions workflows, and write step summaries. Redact diagnostic output and bound subprocess capture.
- Build and inspect Python distributions with `check package-health --build`. Optionally install wheels and verify imports in a fresh environment.
- Add packaging as a runtime dependency for Python version and requirement handling.

## 0.7.0 (2026-12-30)

- Reuse static API checks and saved benchmark comparisons with `check --cache`. Changes to source membership, snapshots, reports or thresholds invalidate the relevant entries.
- Inspect transitive prerequisites, cycles and blocking chains with `check --plan`. Runtime reports trace failed prerequisites.
- Follow declared local package dependencies with `check tests --changed` to test downstream workspace members.
- Set `run = true` under `[tool.pyrepnix.performance]` to run pytest-benchmark against a saved reference. Live measurements run separately from other scheduled checks and always execute fresh. Existing report comparisons remain supported.

## 0.6.0 (2026-12-30)

- Load trusted, installed provider plugins explicitly with `--plugin`. Validate provider declarations and results, and protect baseline findings when plugins are omitted.
- Schedule custom checks and plugins by dependency, show blocked work in previews and keep independent checks running.
- Reuse eligible native Ruff results with `check --cache`. Unsupported inputs fall back to fresh execution.
- Record up to 200 full check summaries per checkout with `--record`. Compare past runs with `history` and browse providers with `dashboard` or `check --dashboard`.
- Snapshot public Python signatures with `snapshot api` and detect breaking changes with `check api-compatibility`. Compare two pytest-benchmark reports with `check performance`.
- Custom check IDs must be non-empty, unique and distinct from built-in providers. A missing prerequisite or an explicit regression check without configuration exits 2.

## 0.5.0 (2026-12-30)

- Fail incomplete native test runs with exit 2 and protect reviewed findings when no tests execute. Explicit or required property testing now verifies that a Hypothesis test ran. Native unittest discovery reports structured counts for each invocation.
- Choose providers with `setup --interactive`. Preview or apply plans across trusted repositories with `sync`, or check for drift with `sync --ci`.
- Recover pyrepnix configuration edits after installer failures when the file has not changed since setup wrote it.
- Report runner overlap, the longest queue and the slowest measured steps in `ci-timing`. Set an optional elapsed-time budget with `--max-wall-seconds`.
- Separate check planning, provider families, runners and output parsers. Exercise the CLI against six pinned Python projects and real failing property tests.

## 0.4.0 (2026-12-16)

- Target a directory with `--isolated-imports` and configure independent working directories and search paths for nested suites. Group failures by cause and suggest local import roots without changing the search path.
- Add `testEvidence` and aggregate test counts to summaries. Preserve the exit codes of existing custom commands.
- Analyze completed GitHub Actions jobs with `ci-timing`, separating queue, setup, execution, cleanup and elapsed time. Compare similar runs and label inferred dependencies.
- Add opt-in platform probes, guard CLI output on strict CP1252 pipes and check installed packages on Windows and macOS alongside Linux CI.

## 0.3.0 (2026-12-16)

- Verify custom test commands with fresh JUnit XML or JSON and a minimum executed count. Label unverified successes and protect baselines after incomplete runs.
- Add `check tests --isolated-imports` with configurable working directory, search path and one-file reproduction commands.
- Preview check scopes with `check --plan`, explain full checks after configuration changes and estimate durations from a previous JSON report.
- Include pre-run Git identity, selection inputs, provider state, available versions, test counts and optional CI timing in JSON.
- Run acceptance suites concurrently, share quality checks across the Linux matrix and test reports and isolated imports on Windows. Gate PyPI publishing on CI for the exact commit being packaged.

## 0.2.3 (2026-12-16)

- Add a quick start, category and provider suggestions, flexible placement of `-C` and `--no-color`, and space-separated provider IDs for `setup --select`.
- Show a sample finding per tool, include the settings in setup previews, and apply `--only-new` to every report format.
- Preserve baselines after incomplete checks and failed writes. Refuse to replace unrelated files.
- Report unreadable tool output and coverage.py threshold failures. Respect category filters for Pylint and required tests in workspaces.
- Recommend pytest when no test runner is configured, recognize test-only projects and classify Python files in a single pass.
- Run both acceptance suites in CI.

## 0.2.2 (2026-12-15)

- Prevent category-specific checks from overwriting or pruning unrelated baseline findings.
- Omit the resolved count for partial or incomplete checks and report malformed baseline data clearly.
- Make the file-permissions test respect the environment's umask.

## 0.2.1 (2026-12-15)

Gaps found by running 0.2.0's `setup --yes` and then `check` on a real repository:

- A tool found on `PATH` (outside the project's virtual environment) now counts once the repository configures it, so the `[tool.mypy]` and `[tool.ruff.format]` sections that `setup` adds make `check` run mypy and the Ruff formatter instead of leaving those categories "partial".
- `setup` writes `files = [...]` into a new `[tool.mypy]` section, listing the packages and top-level modules, so mypy no longer stops on scratch folders with same-named scripts ("Duplicate module named ...").
- New `test-command` provider: a runner script such as `tests/run.sh` replaces unittest discovery, and `[tool.pyrepnix.tests] command` replaces pytest and unittest. Tests and coverage get their own timeout, `[tool.pyrepnix.tests] timeout-seconds` (default 1800 seconds), instead of the 300-second limit for other tools.
- The changelog check accepts `docs/releases.md` (and `RELEASES.md`, `release-notes.md`, and changelog names in `docs/`).
- New built-in `publish-workflow` provider for Package publishing: a workflow that publishes to PyPI (`pypa/gh-action-pypi-publish`, `twine upload`, `uv publish`, ...) counts, and pyrepnix flags one that uses a stored token or lacks `id-token: write`.

## 0.2.0 (2026-12-15)

Monorepos and incremental checks:

- Workspace scopes: `pyrepnix audit` lists the root and the members of a uv workspace (or nested packages up to depth 3); `check` runs pytest once per scope, names the scope on results and findings, and `[tool.pyrepnix.scopes."<path>"]` overrides category modes per scope.
- `pyrepnix check --changed [BASE]`: give file-level providers only the files changed in git (also since `BASE`), skip those with none, run pytest only in affected scopes, and leave whole-program providers and baselines alone.

Gaps found by running 0.1.0 on real repositories:

- New `unittest` provider for the `tests` category: a standard-library suite (`python -m unittest discover`, or test files that import `unittest`) now counts as tests when pytest is not used, and failures are reported per test. Start directories are taken from the project's own `unittest discover -s ...` invocations.
- Ruff lints the paths the project's automation lints (`ruff check src tests` in CI), instead of every folder in the repository; a pre-commit hook or a bare `ruff check` still means the whole repository. `pyrepnix fix` uses the same paths.
- When pytest and coverage.py are both active, `check` runs the test suite once under coverage and reports both results from that run, instead of running it twice.

## 0.1.0 (2026-12-15)

- First release: `pyrepnix audit`, `pyrepnix check`, and `pyrepnix categories` for Python repositories.
- 27 built-in providers across 17 health categories, with console, JSON, SARIF, GitHub annotation, and Markdown output.
- Optional `[tool.pyrepnix]` configuration and a reviewed-findings baseline.
- `pyrepnix setup`: preview a plan (`--plan`, text or `--format json`, `--select ids`), apply it after confirmation (`--yes` off a terminal) by appending `[tool.X]` sections to `pyproject.toml` and running the environment manager's install command, or apply a saved plan with `--apply-plan <file>` only when the repository still matches it.
- `pyrepnix fix [category] [--no-check]`: run the active providers' auto-fixers, then re-check the fixed categories.
