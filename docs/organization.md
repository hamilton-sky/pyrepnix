# Organization policy

Share a local TOML file or an [immutable registry reference](registry.md) with repositories that participate in the same quality program.

```toml
[policy]
name = "engineering"
version = "1"
required-categories = ["lint", "types", "tests", "coverage"]
severity-threshold = "warning"
min-lines = 80
min-branches = 70
min-changed-lines = 90
max-complexity = 10
max-wheel-size-mb = 5
```

All fields except name and version are optional. Name and version are nonempty strings.
Coverage percentages range from 0 to 100. Complexity is a positive integer and the
wheel size limit is a positive number in MiB. Only the documented keys are accepted.

Apply it for a single check, audit or explanation:

```sh
pyrepnix check --policy engineering.toml
pyrepnix audit --policy engineering.toml --format json
pyrepnix explain coverage --policy engineering.toml
```

Required categories and numeric limits are merged with stricter repository settings.
A maximum complexity limit enables the built-in static source analysis and ensures
warnings fail the check. Coverage budgets require existing coverage configuration.
Wheel budgets require explicit `package.build = true` in the repository or the
check's explicit build flag. A repository must authorize execution categories that
it has disabled, including custom checks. The policy cannot provision tools, supply
commands, configure network services, or authorize execution.

To inventory local repositories without executing checks:

```sh
pyrepnix policy engineering.toml /work/api /work/library --format json
```

This reports weaker local settings as drift, including scoped overrides and missing
required providers. The policy identity includes the SHA-256 digest of its exact bytes,
its name, version, and resolved local path. A stricter local limit is compliant.
The inventory exits unsuccessfully when drift or missing requirements exist.
It provides configuration evidence only. A successful health check is needed to
verify actual findings, coverage and budgets.

Resolve relative policy files from the invoking directory and repository targets
from the directory selected by `-C`. To enforce a policy, run the full check.
Changed-file filters, probes, isolated imports and selections omitting required
categories cannot establish compliance.
