# Follow-ups: setup-and-fix

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 01-fix-command (left for later)

- 1. minor plans/setup-and-fix/map.md: the 01 line was appended under "## Open questions" after `- none`, as a bare line. Move it to "Decisions so far" or drop `- none`. (pair review)
- 2. minor src/pyrepnix/fix.py: `_run_fixer` re-runs resolve_command already done by detect; the None branch is defensive only. No change needed. (pair review)

## 03-setup-apply (left for later)

- 1. minor src/pyrepnix/setup.py _write_atomic: the folder is not fsynced after os.replace, and copymode does not keep ownership; optional hardening. (no rule) (pair review)
- 2. minor src/pyrepnix/setup.py apply_plan: only pyproject.toml itself is checked for being a symlink, not a symlinked parent folder; the user's own repository layout, so not rated higher. (no rule) (pair review)
