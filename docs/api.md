# Python API

Starting with pyrepnix 1.0, the typed public entry points are available in
`pyrepnix.api`. Install pyrepnix into your application environment to use them.

```python
from pathlib import Path
from pyrepnix.api import APIError, audit, check, plan

repo = Path("/path/to/repository")
try:
    inventory = audit(repo)
    preview = plan(repo, category="lint")
    result = check(repo, category="lint")
except APIError as error:
    print(error)
    raise SystemExit(error.exit_code)

print(result.to_dict()["summary"])
raise SystemExit(result.exit_code)
```

All three functions accept a string or path-like repository root, defaulting to
the current directory. They return a `Report` with two public attributes,
`exit_code` and `report`. The latter is a JSON-compatible dictionary, also
available through `to_dict()`. Its fields, schema version, and redaction follow
the equivalent CLI JSON report. The functions do not emit CLI reports to stdout.

- `audit(path, *, plugins=(), scopes=False)` inventories configured checks
  and gaps. Set `scopes=True` for workspace-member coverage.
- `plan(path, *, category=None, plugins=(), strict=False, changed=False,
  base=None, history=None)` previews the same checks as the CLI, without
  invoking providers. An optional history file supplies duration estimates.
- `check(path, *, category=None, plugins=(), strict=False, use_baseline=True,
  changed=False, base=None, only_new=False)` executes active checks.
  Set `use_baseline=False` to ignore reviewed findings and
  `only_new=True` to filter existing findings from the report.

For check and plan, `category` selects one category, `strict` requests strict
verification, `changed=True` selects Git changes, and `base` optionally selects
changes since a Git commit. With neither changed option enabled, checks cover
the full repository.

Plugins are loaded only when their installed entry-point names are explicitly
supplied in `plugins`. Check may execute project code and commands, and plugins
can execute code when loaded. Use the API with repositories and plugins that
you trust. The API does not write or prune baselines, enable result caching,
record check history, perform setup, or automatically fix findings.

## Status and errors

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Check completed with findings |
| 2 | Required coverage is missing, a plan is blocked or unavailable, or a check is incomplete |

Configuration, baseline, repository access, invalid selection, plugin loading,
and Git change-selection errors raise `APIError`, with a redacted message and
`exit_code=2`. A completed report with exit code 1 or 2 is returned normally.

The public compatibility boundary is `pyrepnix.api`, including these functions,
their documented parameters, `Report`, and `APIError`. The underlying
provider orchestration and implementation modules may evolve independently.
