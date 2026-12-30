# API compatibility and performance regression checks

PyRepnix offers two built-in checks that compare a checkout against reference data you choose. They are opt-in and need their own configuration. Both participate in `audit`, `check --plan`, `check`, and the usual JSON and SARIF reports. Set the category to `required` to make an unconfigured check fail CI.

## Python API compatibility

Choose the package directories or individual Python modules that make up the public API. In `pyproject.toml`, configure the following settings.

```toml
[tool.pyrepnix.api-compatibility]
paths = ["src/my_package"]
baseline = ".pyrepnix-api.json"

[tool.pyrepnix.categories]
api-compatibility = "required"
```

A standalone `pyrepnix.toml` uses the same tables without the `tool.pyrepnix.` prefix.

At a known-good release or commit, save a snapshot and commit the resulting JSON file alongside the configuration.

```sh
pyrepnix snapshot api
```

Then run the check after making changes.

```sh
pyrepnix check api-compatibility
```

The snapshot includes public modules, classes, declared methods, functions, and named attributes. PyRepnix reads source with Python's AST parser and never imports or executes the project to obtain this data. Public names use the Python convention of excluding names beginning with an underscore. Public definitions in `__all__` and instance protocol methods such as `__init__` are included, as are local re-exports from package initializers. For a namespace package, configure its import-root directory to preserve the namespace in module names.

The check reports removed public symbols, changes to existing callable parameters or defaults, added required parameters, and changes to annotations, async status, or method binding. It accepts additional public symbols and optional parameters that preserve existing call signatures. The file, rule, and qualified name in a finding identify the affected API. The same compatibility check runs across the configured API when `--changed` is used.

Static snapshots require a literal list or tuple for `__all__` (literal additions using `+=` are also supported). Package star imports and explicitly listed names without resolvable definitions report an error. Public external re-exports are recorded as symbolic references. Generated methods, runtime modifications, inherited member signatures, overload sets beyond the last declaration, and behavioral compatibility require separate tests. Annotation and default expressions are compared statically, so review flagged expression changes for their compatibility impact.

After reviewing an intentional breaking change, explicitly refresh the snapshot:

```sh
pyrepnix snapshot api --overwrite
```

Snapshot generation refuses to replace unrelated files. A normal check only reads the snapshot. If the snapshot is missing, invalid, or was created with a different set of API paths, the check exits with an error. The snapshot directory must already exist inside the repository.

## Performance regression

The performance check consumes measured [pytest-benchmark](https://pytest-benchmark.readthedocs.io/) JSON reports. Install and configure any benchmark suite in your own project. For example:

```sh
pytest tests/benchmarks --benchmark-only --benchmark-json=benchmarks/reference.json
```

Keep a reference from a known-good release and produce a current report with the same benchmarks, Python version, dependencies, and comparable machine conditions:

```sh
pytest tests/benchmarks --benchmark-only --benchmark-json=benchmarks/current.json
```

For example, place the following configuration in `pyproject.toml`:

```toml
[tool.pyrepnix.performance]
baseline = "benchmarks/reference.json"
report = "benchmarks/current.json"
max-regression-percent = 10.0

[tool.pyrepnix.categories]
performance = "required"
```

PyRepnix compares the `stats.mean` (seconds) of each benchmark in the reference with the matching current benchmark, using its `fullname` (or `name` when `fullname` is absent). Here a 10% slowdown passes and a larger slowdown produces a finding. The default limit is 10%. New benchmarks are permitted. Missing reference benchmarks, duplicate names, malformed reports, and invalid timing values are errors.

```sh
pyrepnix check performance
```

Run the benchmark suite before invoking the check, including in CI. Keep the reference report separate from the current report and update it only after reviewing the new measurements. The findings describe the affected benchmark, reference and current mean time, and configured limit.

## Exit codes

- `0` — the selected checks pass.
- `1` — compatibility or performance findings violate the severity threshold and baseline policy.
- `2` — a configured check needs usable reference or measurement data, failed to run, or a required category has no active provider.

These opt-in checks can use the global finding baseline like other providers. The API snapshot and benchmark reference are separate comparison inputs.
