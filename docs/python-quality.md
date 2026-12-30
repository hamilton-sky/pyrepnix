# Python quality checks

Pyrepnix includes three optional static checks that use the Python standard library AST. They read production Python source without loading or executing project modules. Enable them in `pyproject.toml`.

```toml
[tool.pyrepnix.quality]
tools = ["complexity", "duplicate-blocks", "import-cycles"]
max-complexity = 10
min-duplicate-lines = 8
```

- `complexity` (lint) starts at one per named function and counts conditional branches, loops, exception handlers, Boolean operators, comprehensions, and non-default match cases. Nested functions are measured independently. A function exceeding `max-complexity` produces a warning.
- `duplicate-blocks` (duplication) finds repeated contiguous Python statements, comparing AST structure while ignoring formatting and comments. Imports, standalone strings and function or class declaration headers do not count as repeatable statements. `min-duplicate-lines` counts lines of normalized Python statements. Findings identify both matching locations. Highly repetitive input may exceed the bounded comparison budget and produce an incomplete analysis error.
- `import-cycles` (architecture) resolves static absolute and relative imports to unambiguous repository-local modules, including conventional `src/` layouts. It reports a representative cycle in each mutually dependent group. Dynamic imports are outside the static analysis.

Run `pyrepnix check lint`, `pyrepnix check duplication`, or `pyrepnix check architecture` to select the respective category after configuration. Findings use repository-relative paths and line numbers. Invalid Python source produces an analysis error finding so a syntax failure cannot silently appear as a successful check.
