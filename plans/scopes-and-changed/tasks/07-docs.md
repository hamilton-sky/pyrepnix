# Document scopes and `--changed` in README and CHANGELOG

Type: task
Status: resolved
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

**Built**: `README.md` (commands table row, "Monorepos and workspaces" section with scopes, per-scope pytest, scope config example, `--changed`; Roadmap section removed since its only line is done), `CHANGELOG.md` (two bullets).

**Proof**: `grep -c -- "--changed" README.md` printed 5, exit 0; `grep -c "tool.pyrepnix.scopes" README.md` printed 1; `grep -c -- "--changed" CHANGELOG.md` printed 1; `pyrepnix check` printed `Result: healthy — 0 findings`, exit 0.

**Decisions**: removed the whole empty Roadmap heading, not just the line. Commands table row is `check [category] --changed [BASE]` so the category-first order is shown.

**Shortcuts taken**: none.

**For later tickets**: none.
