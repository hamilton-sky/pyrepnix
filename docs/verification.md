# Execution coverage

A successful exit from a repository-wide command does not establish which member packages were checked. A member's lint, format, types, tests or property-testing category explicitly set to `required` must have verified execution coverage, even without `--strict`.

```toml
[tool.pyrepnix.scopes."packages/service".categories]
lint = "required"
format = "required"
types = "required"
tests = "required"
```

Use `pyrepnix check --strict` or `[tool.pyrepnix.workspace] verify-coverage = true` to require evidence from these selected active categories across applicable scopes. Scopes configured `off` are exempt. Changed-file checks verify matching changed files for lint and formatting, and affected test scopes. Whole-program checks continue to inspect their full targets. `check --plan` describes commands without running a provider or its inventory command.

The JSON report includes `coverageEvidence` entries for checks subject to verification. These identify a category and scope, whether the check executed, and whether its scope coverage was verified. For file-level evidence, `filesChecked` lists observed repository files and `filesExcluded` lists expected files omitted by the provider. Missing required evidence produces exit status 2, even when the provider reports no findings.

- Ruff lint obtains an inventory using `ruff check --show-files` with the actual check's options and targets.
- Ruff format observes file paths through verbose output during the original check, disabling its incremental cache. Ruff's formatter does not expose `--show-files`.
- mypy observes explicit source inputs through verbose output from the original type check. This is source selection evidence. It does not establish annotation completeness or that individual rules are enabled.
- Scope-specific pytest runs must have nonzero executed test counts. Property-testing also requires observed property execution. Aggregate reports from a root-only custom command cannot establish member scope coverage.
- Other providers and arbitrary custom commands may not expose sufficient evidence. Required coverage remains incomplete when it cannot be verified, so these checks may need a supported provider or evidence mechanism.

Verification bypasses the PyRepnix result cache. For a full workspace check using a previous baseline, an existing file previously reported by Ruff or mypy must be observed again before its missing finding can count as resolved. Excluding the file from a tool's targets cannot resolve the baseline finding. These checks use provider output, so a provider version without the necessary inventory diagnostics will report unknown or incomplete coverage.
