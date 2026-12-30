# Provider plugins

Use provider plugins to add checks that produce native PyRepnix findings, participate in category selection and appear in audit and check reports.

Plugins are Python code installed into the environment that runs PyRepnix. Select each trusted plugin explicitly with `--plugin NAME` on `check`, `audit` or `categories`. Repeat the option to select multiple plugins. PyRepnix loads only the selected names from the `pyrepnix.providers` entry point group. Repository dependencies and configuration cannot enable a plugin.

```sh
pyrepnix audit --plugin example-readme
pyrepnix check documentation --plan --plugin example-readme
pyrepnix check documentation --plugin example-readme --format json
pyrepnix categories --plugin example-readme
```

Loading a plugin imports its package and may run its entry point factory. Audit and check planning can also call detection hooks supplied by the plugin. Select only plugins whose code you trust. Check planning avoids invoking the provider's runner.

## SDK compatibility

Starting with PyRepnix 1.0, import the plugin SDK from `pyrepnix.sdk`. The SDK exports:

- `PLUGIN_API_VERSION` (currently `1`), `Provider`, `RunInput`, `Outcome` and `Runner` for provider descriptors and callbacks.
- `Finding`, `Severity`, `Priority` and `TestCounts` for reporting.
- `Config` and `RepositoryContext` for callback inputs, which should be treated as read-only.
- `CommandResult` and `run_command` for running tools with a timeout and capturing command evidence.
- `CATEGORY_IDS` for the supported health category identifiers.

Declare `api_version=PLUGIN_API_VERSION` when targeting the installed SDK and constrain the plugin package's PyRepnix dependency to the compatible major release (for example, `pyrepnix>=1.0,<2`). PyRepnix 1.x maintains backward compatibility for these SDK exports and their documented plugin behavior. Compatible optional fields, category IDs and other capabilities may be added. Breaking changes to the SDK contract require a new API version. Developers should keep their declared version and package requirements aligned with the SDK versions their plugin has been tested against.

When loading a selected plugin, PyRepnix rejects declarations other than the supported integer version with a configuration error. This applies equally to a descriptor and the descriptor returned by a factory. A provider without a version declaration continues to load under the legacy contract. Imports from internal PyRepnix modules remain implementation details and are outside the SDK compatibility guarantee.

## Package a provider

Declare an installed Python entry point in your organization's plugin package. It can refer to a `Provider` object or a zero-argument function returning a `Provider`.

```toml
[project.entry-points."pyrepnix.providers"]
example-readme = "pyrepnix_example.provider:README_PROVIDER"
```

The entry point name is the value passed to `--plugin`. The provider itself must have a unique `id` that does not overlap a built-in provider, another selected plugin, or a project custom check. Its category and any `extra_categories` must be existing PyRepnix categories. Use `pyrepnix categories` to see the available IDs.

```python
from pyrepnix.sdk import PLUGIN_API_VERSION, Finding, Outcome, Provider, RunInput


def check_readme(inp: RunInput) -> Outcome:
    if inp.ctx.has_file("README.md"):
        return Outcome()
    return Outcome(
        findings=[Finding("example-readme", "documentation", "missing-readme", "warning", "Add a README.md.")]
    )


README_PROVIDER = Provider(
    id="example-readme",
    name="README check",
    category="documentation",
    packages=(),
    binary=None,
    description="Check for a README at the repository root.",
    docs="",
    run=check_readme,
    zero_config=True,
    api_version=PLUGIN_API_VERSION,
)
```

The provider's `run` callable accepts a `RunInput` and returns an `Outcome`. It can return `Finding` objects with its provider ID, an offered category, a rule or finding type, severity, message, and optional file and line information. Set `Outcome.error` on a failure to execute the check. PyRepnix applies the normal severity threshold, baseline handling and reporting to these findings.

Use `packages=()`, `binary=None`, and `zero_config=True` for a check implemented entirely in Python that should be active wherever it applies. For a check backed by an executable, set `binary` and, where applicable, `packages`. The normal provider detection and command resolution use the repository's tools and declared dependencies. The `run` callback receives the resolved command, timeout, private temporary directory, repository context, and selected file paths for providers that support `file_types`.

`applies(ctx)`, `applies_by_config(config)`, and `configured_check(ctx, config)` can implement project detection. Each callback returns a boolean. If a provider needs another check to complete successfully, declare the other provider or custom-check ID in `depends_on`. The check planner and scheduler validate and enforce these dependencies.

PyRepnix's setup and fix commands manage the built-in providers. Install and configure any plugin-specific tooling separately. Once a plugin is selected, its categories and ID can be controlled through the usual `[tool.pyrepnix.categories]` and `[tool.pyrepnix.providers] disable` configuration.

## Run the example

The [example provider package](../examples/provider-plugin/) demonstrates a self-contained check for `README.md`. With PyRepnix 1.x installed in your Python environment, run these commands from the PyRepnix repository.

```sh
python -m pip install ./examples/provider-plugin
pyrepnix categories --plugin example-readme
pyrepnix check documentation --plugin example-readme -C /path/to/project
```

The package exposes the `Provider` descriptor in [provider.py](../examples/provider-plugin/src/pyrepnix_example/provider.py). It checks repository file metadata without invoking a subprocess.
