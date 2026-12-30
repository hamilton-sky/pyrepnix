# Upgrading to PyRepnix 1.x

For repositories using 0.7 through 0.10, keep your existing configuration and
schema version 1 findings baseline. No conversion command is needed. Start on a
clean branch with the same provider versions and Python environment as CI.

1. Save the previous version pin and a copy of the reviewed baseline. Install
   `pyrepnix>=1,<2` in the environment that runs checks.
2. Run `pyrepnix audit --scopes` and `pyrepnix check --plan`. Compare selected
   providers and member paths with the last successful run. Regenerate saved
   setup plans before applying changes. A saved plan is tied to the project
   state and available tools.
3. In a trusted checkout, run `pyrepnix check --format json` with the same
   plugin and policy options as CI. Compare new and existing findings. A missing
   provider or incomplete check requires attention before accepting a baseline.
   Review the full report before using `--write-baseline` or `--prune-baseline`.
4. To roll back, reinstall the previous pin, restore any configuration and
   baseline files you intentionally changed and regenerate the plan. Newer
   settings may be unknown to older releases.

A normal check reads the baseline without rewriting it. Unsupported versions,
duplicate fingerprints and malformed entry metadata prevent replacement.
Fix the reported data or restore a known-good copy. Do not delete the baseline
just to get a passing migration. Missing optional evidence in older reports,
such as coverage details in 0.7, means unknown coverage.

## What stays compatible during 1.x

- The documented [Python API](api.md) preserves its call signatures and return
  contract. New keyword options may be added with compatible defaults.
- [Plugin API 1](plugins.md) retains the documented provider interface and
  entry point group. Move imports to `pyrepnix.sdk`, declare `api_version=1`
  and bound your dependency to `pyrepnix>=1,<2`. Legacy providers without a
  declaration remain accepted. Explicit selection still imports trusted code.
- Existing valid configuration keys and CLI exit meanings remain supported.
  Exit 0 means the configured gate passed, 1 signals findings or drift and 2
  indicates invalid inputs, a blocked check or insufficient evidence.
- [Schema version 1](schemas.md) retains required fields and their meanings.
  Readers should ignore additional fields and check the integer schema version
  before interpreting reports. A breaking format change requires a new
  schema version and migration instructions. Version 1 baselines remain
  readable during 1.x.

Changes to detection, provider output, dependency versions, file locations or
scope can change findings. The compatibility policy excludes private imports,
terminal layout, internal caches, history database layout and generated setup
commands. Use exported JSON for long-term storage.
