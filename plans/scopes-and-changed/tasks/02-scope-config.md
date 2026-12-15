# Parse and validate per-scope category modes

Type: task
Status: open
Blocked by: 01
Test first: yes
Level: 2
Story: scopes
Touches: src/pyrepnix/config/settings.py, src/pyrepnix/cli.py, tests/test_detect_and_config.py

In `src/pyrepnix/config/settings.py`: add `"scopes"` to `TOP_KEYS`; add `scope_modes: dict[str, dict[str, str]]` to `Config`; parse `data["scopes"]` in `parse_config` as a table of scope path to table, each with only the key `categories` (unknown keys fail through `_check_keys`, with the suggestion), whose values follow the same rules as the top-level `categories` (category id in `CATEGORY_IDS` with `_suggest`, mode in `MODES`, a plain string or `{ mode = "..." }`). Extend `Config.mode(category, scope=None)`: with a scope, return `scope_modes[scope][category]` when set, else the repo-wide mode; without a scope, behave exactly as today.

`load_config(root, pyproject, scopes: Collection[str] | None = None)`: when `scopes` is given, every key of `scope_modes` must be one of them, else `ConfigError(f"Unknown scope '{path}'.{_suggest(path, list(scopes))}")`. In `main` in `src/pyrepnix/cli.py`, pass `[s.path for s in ctx.scopes]` (from ticket 01) so the error exits 2 with `pyrepnix: invalid configuration: ...` like the other configuration errors. Existing callers that omit `scopes` keep working.

## Not in this ticket

- Applying scope modes when planning and filtering check results (ticket 03).
- README text for the `scopes` table (ticket 07).

## Done when

- `tests/test_detect_and_config.py` gains tests proving: a valid `scopes` table parses and `mode("tests", "packages/a")` returns the override while `mode("tests")` and `mode("tests", "packages/b")` return the repo-wide mode; an unknown category in a scope, an unknown key in a scope table and a bad mode each raise `ConfigError` with the existing message style (`Did you mean` where close); `load_config(..., scopes=[".", "packages/a"])` rejects `packages/c` with `Unknown scope 'packages/c'.`; through the CLI (`main(["-C", root, "check"])` on a workspace fixture with `[tool.pyrepnix.scopes."packages/x"]`) the exit code is 2 and stderr contains `Did you mean 'packages/a'?`. `python -m pytest tests/test_detect_and_config.py -q` passes.
- All existing tests still pass: `python -m pytest -q`.

```check
$ python -m pytest tests/test_detect_and_config.py -q
prints passed
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 2, § Interfaces (Configuration)
- `src/pyrepnix/config/settings.py` (`parse_config`, `_check_keys`, `_suggest`, `load_config`), `src/pyrepnix/cli.py` (`main`, the `load_config` call)

## Answer
