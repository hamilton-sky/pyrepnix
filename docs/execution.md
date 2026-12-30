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

The scheduler runs ready checks in parallel up to `[tool.pyrepnix.execution] jobs`. A passing check or a warning below the severity threshold satisfies a prerequisite. A failed, incomplete, unavailable or skipped prerequisite blocks its dependents. A cycle or a prerequisite missing from the selected plan produces an error. The category and changed-file selection rules still apply, so select the prerequisite checks as well as their dependents. Independent checks continue running even when another dependency chain is blocked. Actual cycle members are identified independently of checks blocked downstream. The report includes blocked results and returns exit code 2 for incomplete checks.

`pyrepnix check --plan` displays declared prerequisites, all reachable prerequisite tasks, cycle members and blocking paths identified without execution. With `--format json`, each planned result includes `dependsOn`, `dependencyTasks` (direct scheduled work), `transitiveDependencyTasks` (all reachable work, including direct prerequisites), `dependencyCycle` (members of its cycle, if any), `blockedReason`, `blockedKind`, `blockedBy` and `dependencyChains`. A chain lists the affected task followed by prerequisites leading to a missing or unavailable check or a cycle. Cycle members have `blockedKind: "cycle"`, checks with a missing selection have `"missing"`, and checks blocked downstream have `"prerequisite"`. Results also record `blockedBy`, `blockedKind` and `dependencyChains` when prerequisites prevented execution, including the paths to a prerequisite that failed at runtime (`"failed"`).

When several paths lead to the same runtime failure, PyRepnix shows one shortest chain to that failure. `blockedBy` still lists all immediate blockers.

## Workspace test selection

`pyrepnix check tests --changed --plan` follows local package dependencies in reverse. For a change in a library, the plan includes tests of direct and indirect consumers, even when the library has no tests of its own. The root test scope is always eligible. Per-scope category settings still apply.

PyRepnix matches normalized distribution names from the current checkout, including project dependencies, extras, dependency groups, supported package-manager declarations and member requirements files. It includes conditional dependencies conservatively. Dynamic dependency declarations or unparseable member metadata broaden the test selection to every eligible scope. Run a full check after renaming or removing packages, or when dependencies are implicit in imports.

For automatic selection, [incremental checks](incremental.md) track the last successfully checked clean Git revision.

## Opt-in result cache

Use `pyrepnix check lint --cache` for local repeated checks. The cache supports the built-in Ruff linter and formatter when the command resolves directly to a native executable, [native Python quality checks](quality-cache.md), static API compatibility checks, and compare-only performance regression checks. Test runners, coverage, benchmark execution, custom checks, probes, plugin providers, and other tools execute normally. Baseline write and prune operations require fresh execution.

A Ruff cache entry is keyed by the repository path, selected tool and targets, configuration, executable content, environment, PyRepnix version, and a content snapshot of repository inputs. New, modified and removed files invalidate the snapshot. The cache also accounts for Git ignore configuration. Inputs must be regular readable files and fit within a bounded snapshot. External Ruff configuration, environment-manager wrappers, symlinked repository inputs, and unsupported configuration such as external `extend` directives trigger fresh execution. Errors and incomplete executions are never cached. Eligible fresh runs bypass Ruff’s own incremental cache to avoid stale results after source changes. For API compatibility, the cache fingerprints the configured Python source modules, their package names, and the API reference snapshot. For compare-only performance checks, the two measurement files and regression threshold determine reuse. Both include provider configuration, Python and PyRepnix versions, and scope attribution. Unrelated edits do not invalidate these static checks. Symlinked inputs and unreadable, malformed, or stale cache entries trigger fresh execution.

The local JSON records live outside the repository at `$XDG_CACHE_HOME/pyrepnix/checks-v1` (default `~/.cache/pyrepnix/checks-v1`). Delete this directory to clear stored results. Findings are retained before baseline classification, and current baseline rules are applied on each run. A hit's result has `cacheHit: true`, `executed: false`, and `cachedDurationMs` from the earlier execution. The report summary includes `cacheHits`.
