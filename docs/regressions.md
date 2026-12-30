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

In compare-only mode, run the benchmark suite before invoking the check, including in CI. Keep the reference report separate from the current report and update it only after reviewing the new measurements. The findings describe the affected benchmark, reference and current mean time, and configured limit.

### Automatic benchmark execution

To have PyRepnix measure the current checkout during the performance check, install pytest and pytest-benchmark in your project's environment and opt in explicitly.

```toml
[tool.pyrepnix.performance]
baseline = "benchmarks/reference.json"
run = true
benchmark-paths = ["tests/benchmarks"]
timeout-seconds = 300
max-regression-percent = 10.0
```

Create the reference on a known-good revision with the same paths and environment. For the example above, run the following commands from the project root.

```sh
mkdir -p benchmarks
pytest tests/benchmarks --benchmark-only --benchmark-json=benchmarks/reference.json
pyrepnix check performance --plan
pyrepnix check performance
```

Omit the `report` setting in this mode. PyRepnix resolves pytest using the project environment and runs it with `--benchmark-only`, writing fresh JSON and benchmark storage in a private temporary directory. The reference file is read before collecting benchmarks and is never a report destination. Each check runs the suite again. PyRepnix waits for other scheduled work to finish and runs the measurement alone. The JSON plan marks it with `exclusive: true`. Use only trusted projects because collection and execution run project code. `audit` and `check --plan` do not execute benchmarks.

A full check can also collect benchmark tests as part of the regular pytest suite. Use `pyrepnix check performance` to run only the measurement. In workspaces, a live finding with a recognizable pytest file path inherits that file’s scope. Unresolved benchmark names remain visible when any scope enables performance.

The optional `benchmark-paths` array selects repository-relative files or directories. If omitted, pytest discovers tests using its normal discovery settings. PyRepnix clears pytest's environment and configuration `addopts` for this invocation to avoid unintended extra report destinations. The optional positive `timeout-seconds` overrides the general execution timeout. A missing executable or plugin, timeout, unsuccessful pytest exit, invalid report, or missing reference benchmark results in a check error. Run `pyrepnix check performance` on a quiet machine for consistent measurements.

### Benchmark budgets

Set optional limits for individual benchmarks by their exact reported `fullname` (or `name` when `fullname` is absent). For example:

```toml
[tool.pyrepnix.performance.budgets."tests/benchmarks/test_speed.py::test_lookup[small]"]
max-mean-seconds = 0.005
max-p95-seconds = 0.008
max-regression-percent = 4.0
```

Each budget can specify one or more limits. The absolute mean and p95 limits apply to the current measurement, including new benchmarks. A per-benchmark percentage overrides the global percentage for that benchmark and requires a matching reference. The p95 uses the nearest-rank percentile of the positive finite raw timing samples in `stats.data`, in seconds. Use pytest-benchmark's JSON export with `--benchmark-save-data` when collecting reports for p95 budgets. In automatic mode PyRepnix includes that option when a p95 budget is configured. A timing equal to its limit passes. Missing budgeted benchmarks or missing or invalid timing samples required by a p95 budget cause a check error.

## Exit codes

- `0` — the selected checks pass.
- `1` — compatibility or performance findings violate the severity threshold and baseline policy.
- `2` — a configured check needs usable reference or measurement data, failed to run, or a required category has no active provider.

These opt-in checks can use the global finding baseline like other providers. The API snapshot and benchmark reference are separate comparison inputs.
