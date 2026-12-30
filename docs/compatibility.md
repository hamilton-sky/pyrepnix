# Real-project compatibility tests

The [matrix](../scripts/compatibility.json) pins 60 distinct public Python
repositories by commit. It includes web frameworks, packaging tools, test
runners, HTTP clients, CLI libraries and multi-package workspaces.
The [workflow](../.github/workflows/compatibility.yml) runs weekly, on demand
and as a release gate. A failed project blocks publication.

Install this checkout in a virtual environment. From the repository root run

```sh
python -m pip install .
python scripts/compatibility.py --list
python scripts/compatibility.py --project pallets/flask --project pypa/build
python scripts/compatibility.py
```

Listing is offline. The other commands require Git and network access. Up to
four temporary checkouts run concurrently. The harness checks out each pinned
revision, verifies HEAD and calls the installed CLI in isolated Python mode
from outside each checkout. It compares the detected environment manager,
scope count, test discovery and expected active providers against the matrix.
It checks both execution and setup plans and verifies that Git status is unchanged.

These checks cover detection and planning. They do not install project
dependencies, execute upstream tests or apply setup changes. A check plan may
report unavailable tools in the isolated environment. This is expected.

To update a pin, inspect the upstream changes and run the selected project.
Review any new providers, workspace boundaries or diagnostics before changing
expectations. Keep the SHA and the reviewed expectations together in the
manifest. Run the full matrix before releasing.
