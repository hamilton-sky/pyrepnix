# Document `setup` and `fix` in the README and CHANGELOG

Type: task
Status: open
Blocked by: 01, 04
Test first: no
Level: 1
Builder: docs
Reviewer: none
Touches: README.md, CHANGELOG.md

In `README.md`: add rows for `pyrepnix setup --plan [--format json] [--select ids]` (Changes files? No), `pyrepnix setup [--yes]` (Yes), `pyrepnix setup --apply-plan <file>` (Yes) and `pyrepnix fix [category] [--no-check]` (Yes) to the "## Commands" table; turn step 2 of "## The workflow" into `setup` and mention `fix` after `check`; change "## Security and trust" so it says pyrepnix installs nothing unless you run `setup`, which asks first, appends only, and recomputes saved plans; remove the two delivered items from "## Roadmap". In `CHANGELOG.md`: add lines for `setup` and `fix` under "0.1.0 (unreleased)". Wording must match the behaviour in spec.md (exit codes, `--yes` off a terminal).

## Not in this ticket

- A new version number in `src/pyrepnix/__init__.py`; the release stays 0.1.0 (unreleased).
- Code changes of any kind.

## Done when

- The README commands table has the `setup` and `fix` rows: `grep -q "pyrepnix setup --apply-plan" README.md` and `grep -q "pyrepnix fix \[category\]" README.md` exit 0.
- The roadmap no longer lists `setup` or `fix`, and the security section mentions `setup`.
- `CHANGELOG.md` mentions both commands: `grep -q "pyrepnix fix" CHANGELOG.md` exits 0.

```check
$ grep -q "pyrepnix setup --plan" README.md
exit 0
$ grep -q "pyrepnix setup --apply-plan" README.md
exit 0
$ grep -q "pyrepnix fix \[category\]" README.md
exit 0
$ grep -q "pyrepnix setup" CHANGELOG.md
exit 0
$ grep -q "pyrepnix fix" CHANGELOG.md
exit 0
```

## Reference

- spec.md § Interfaces, § Stories
- README.md sections "## Commands", "## The workflow", "## Security and trust", "## Roadmap"

## Answer

