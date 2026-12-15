# Commands: scopes-and-changed

The real commands for this project, read from its own config (pyproject.toml, .github/workflows/ci.yml) and the brief's Decided line. Approved by a human when the plan is approved. Workers read this file and must not change it.

Mode: `feature`
Test: `pyrepnix check`
Lint: `ruff check . && ruff format --check .`
Typecheck: `mypy`
Smoke: `python -m pytest -q -x`
Quick: `python -m pytest -q {changed:tests/test_*.py}`
Story scopes: `strict`
Story changed: `strict`
Shared: `README.md, CHANGELOG.md, src/pyrepnix/cli.py, src/pyrepnix/check.py`
Sensitive: `scripts/, .feature-flow/`
Acceptance: `python -m pytest plans/scopes-and-changed/acceptance -q`
Builder default: `backend`
