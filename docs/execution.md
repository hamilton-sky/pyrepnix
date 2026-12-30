# Dependency-aware execution and result caching

## Check prerequisites

Add `depends-on` to a custom check to require other provider or custom check IDs to finish successfully before starting it. For example, a generated-source check can require an earlier schema verification check.

```toml
[[tool.pyrepnix.custom-checks]]
id = "schema-verify"
category = "lint"
command = ["python", "scripts/verify_schema.py"]

[[tool.pyrepnix.custom-checks]]
id = "schema-lint"
category = "lint"
command = ["python", "scripts/lint_schema.py"]
depends-on = ["schema-verify", "ruff"]
```

Installed provider plugins can declare equivalent dependencies with `Provider.depends_on`. Use the provider ID, such as `pytest`, to require all its selected scope runs. If pytest and coverage share a single suite execution, a prerequisite on either provider refers to that provider's own result.

The scheduler runs ready checks in parallel up to `[tool.pyrepnix.execution] jobs`. A passing check or a warning below the severity threshold satisfies a prerequisite. A failed, incomplete, unavailable or skipped prerequisite blocks its dependents. A cycle or a prerequisite missing from the selected plan produces an error. The category and changed-file selection rules still apply, so select the prerequisite checks as well as their dependents. Independent checks continue running even when another dependency chain is blocked. The report includes blocked results and returns exit code 2 for incomplete checks.

`pyrepnix check --plan` displays declared prerequisites and any dependency errors that can be identified without execution. `--format json` also includes `dependsOn`, `dependencyTasks` and `blockedReason` for each planned result. Check results include the declared dependency IDs and `blockedBy` when a prerequisite prevented execution.

## Opt-in result cache

Use `pyrepnix check lint --cache` for local repeated checks. The cache currently supports the built-in Ruff linter and formatter when the command resolves directly to a native executable. Test runners, coverage, custom checks, probes, plugin providers, and other tools execute normally. Baseline write and prune operations require fresh execution.

A cache entry is keyed by the repository path, selected tool and targets, configuration, executable content, environment, PyRepnix version, and a content snapshot of repository inputs. New, modified and removed files invalidate the snapshot. The cache also accounts for Git ignore configuration. Inputs must be regular readable files and fit within a bounded snapshot. External Ruff configuration, environment-manager wrappers, symlinked repository inputs, and unsupported configuration such as external `extend` directives trigger fresh execution. Errors and incomplete executions are never cached. Eligible fresh runs bypass Ruff’s own incremental cache to avoid stale results after source changes. The cache is advisory and unreadable, malformed, or stale entries are ignored.

The local JSON records live outside the repository at `$XDG_CACHE_HOME/pyrepnix/checks-v1` (default `~/.cache/pyrepnix/checks-v1`). Delete this directory to clear stored results. Findings are retained before baseline classification, and current baseline rules are applied on each run. A hit's result has `cacheHit: true`, `executed: false`, and `cachedDurationMs` from the earlier execution. The report summary includes `cacheHits`.
