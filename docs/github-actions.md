# GitHub Actions

Preview an optional CI workflow as part of setup.

```bash
pyrepnix setup --ci github --plan
pyrepnix setup --ci github --plan --format json > plan.json
pyrepnix setup --apply-plan plan.json --yes
```

To apply a freshly computed plan, run `pyrepnix setup --ci github --yes`.
Setup creates `.github/workflows/pyrepnix.yml` only if the path is available.
An identical workflow makes repeat setup idempotent. Different content or an
unsafe path produces a conflict. Saved plans verify the workflow path and content
along with the dependency files before applying changes.

The workflow runs on pushes and pull requests with read-only repository
permissions, installs project dependencies using the detected environment manager,
and pins PyRepnix to the setup command's version. Review installation commands
for any repository-specific private dependencies, dependency groups or Python
version constraints before committing the workflow.

`pyrepnix check --format github` emits GitHub annotations and appends a redacted
Markdown report to `GITHUB_STEP_SUMMARY` when the environment variable is set.
