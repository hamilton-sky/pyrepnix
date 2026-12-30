# Incremental checks

Use `pyrepnix check --incremental` during local development. Start from a
clean Git checkout. A successful run that executed checks records the commit
outside the repository. Later runs narrow eligible file and workspace checks
to changes since that commit, including staged, unstaged and untracked files.
A failed run, a dirty working tree or a preview cannot advance this checkpoint.

```sh
pyrepnix check lint --incremental
pyrepnix check lint --incremental --plan --format json
pyrepnix check lint --incremental --cache
```

The plan describes the selected base and reason under `incremental`. Check
reports use `inputs.incremental`. Whole-project tools may still run. The
existing [workspace impact rules](execution.md) apply, including dependencies
between members. Use a regular full check to certify a release. Incremental
selection cannot infer all effects of implicit Python imports, external tools
or changes to an interpreter environment.

Checkpoints are scoped by checkout, PyRepnix version, category, strict and
baseline options and provider plan. They store a commit ID in
`$XDG_CACHE_HOME/pyrepnix/incremental-v1` (default under `~/.cache`).
Removing the directory resets selection. No network service is involved.

A first run, missing or invalid checkpoint, non-ancestor base, deleted files,
non-Python changes, edits to package initializers, setup scripts or pytest
configuration trigger a full check. The same applies to unreliable Git index
flags, discovered files outside Git's inventory and unsupported repositories.
When a checkout always contains ignored analysis inputs, use explicit
`--changed` with a reviewed base for partial checks.

Use a full check for organization policies, installed plugins, package builds,
baseline writes, recorded runs and the dashboard. Explicit change selection,
probes and isolated imports have their own modes.
