# Document scopes and `--changed` in README and CHANGELOG

Type: task
Status: open
Blocked by: 04, 06
Test first: no
Level: 1
Story: changed
Builder: docs
Touches: README.md, CHANGELOG.md

`README.md`: add `pyrepnix check --changed [BASE]` to the commands table (changes no files); add a "Monorepos and workspaces" section that explains scope detection (uv `[tool.uv.workspace]` members minus exclude, else nested `pyproject.toml` up to depth 3 and what is skipped), per-scope pytest with `--ignore` of nested members, the `scope` field in reports, the `[tool.pyrepnix.scopes."<path>"] categories = {...}` table with an example and the `<category>@<scope>` missing-required entry, and `--changed` (what counts as changed, which providers are narrowed with which files, skipped providers, root config files (every scope affected and file-level providers on the whole tree), whole-program providers unchanged, exit 2 cases, the `--write-baseline` restriction, and to write `check lint --changed` rather than `check --changed lint`). Remove the now-done line from the Roadmap. `CHANGELOG.md`: one bullet under `## 0.1.0 (unreleased)` for scopes and one for `--changed`, matching spec.md.

## Not in this ticket

- Any code change; the behaviour is fixed by tickets 01 to 06.

## Done when

- `README.md` contains `--changed` in the commands table and a `scopes` configuration example; the Roadmap no longer lists workspace scopes or `--changed`.
- `CHANGELOG.md` mentions `--changed` and workspace scopes.
- `pyrepnix check` still passes (codespell and the release-metadata check read these files).

```check
$ grep -c -- "--changed" README.md
exit 0
$ grep -c "tool.pyrepnix.scopes" README.md
exit 0
$ grep -c -- "--changed" CHANGELOG.md
exit 0
$ pyrepnix check
prints Result: healthy
```

## Reference

- spec.md (all stories, § Interfaces)
- `README.md` § Commands, § Configuration, § Roadmap; `CHANGELOG.md`

## Answer
