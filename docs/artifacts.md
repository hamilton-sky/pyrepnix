# Package artifact verification

Enable fresh distribution verification in `pyproject.toml`.

```toml
[tool.pyrepnix.package]
build = true
verify-install = true
verify-imports = true
max-wheel-size-mb = 10
```

Run `pyrepnix check package-health`. The optional provider builds a source
distribution and wheel with an isolated build environment using uv when available,
or `python -m build` when installed. Outputs are placed in a temporary directory.
Audit and planning do not build distributions.

The provider inspects the archives without extracting them. It checks conventional
`src/` and flat package source files (including `py.typed`), suspicious development
files, declared entry points and the built Requires-Python metadata. The wheel budget
measures the compressed file size in MiB.

Installation and imports are optional. Installation creates a fresh virtual
environment, installs the built wheel and resolves its dependencies. Import
verification imports discovered top-level Python modules from outside the checkout.
Build and import execute project code, and dependency resolution may use the network.
Unusual package layouts, generated modules, and platform-specific extensions can
require project-specific verification. Failed build, installation or import stages
report incomplete verification.
