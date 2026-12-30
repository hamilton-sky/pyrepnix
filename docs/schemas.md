# JSON schemas

pyrepnix bundles JSON Schema Draft 2020-12 contracts for its versioned JSON
reports and persisted artifacts. These describe the public version 1 format,
including required fields, nested object types, nullable values and known
enumerations.

| Schema name | Output |
| --- | --- |
| `check` | `pyrepnix check --format json` |
| `audit` | `pyrepnix audit --format json` |
| `check-plan` | `pyrepnix check --plan --format json` |
| `setup-plan` | `pyrepnix setup --plan --format json` |
| `baseline` | `.pyrepnix-baseline.json` |
| `scope-report` | `pyrepnix audit --scopes --format json` or `pyrepnix explain CATEGORY --format json` |
| `api-snapshot` | `pyrepnix snapshot api` output file |
| `history` | `pyrepnix history --format json` |
| `ci-timing` | `pyrepnix ci-timing FILE --format json` |
| `organization-policy` | `pyrepnix policy FILE PATH --format json` |

The alias `plan` resolves to `check-plan`.

Export a schema with the CLI.

```sh
pyrepnix schema check > check.schema.json
pyrepnix check --format json > check.json
```

Python clients can load the same bundled contract and validate reports offline.
Install a JSON Schema validator separately if needed.

```python
import json

from jsonschema import Draft202012Validator
from pyrepnix.schemas import get_schema, list_schemas

print(list_schemas())
with open("check.json", encoding="utf-8") as report:
    Draft202012Validator(get_schema("check")).validate(json.load(report))
```

Each contract declares `schemaVersion: 1`. Clients should tolerate additional
fields where the schema permits them, particularly provider diagnostics and
finding metadata. The baseline contract also accepts older v1 entries that
contain only fingerprints. The schemas describe data shape, while semantic
checks such as repository-relative path safety and whether a setup plan is
still current are enforced by pyrepnix itself.
