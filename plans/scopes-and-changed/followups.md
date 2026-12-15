# Follow-ups: scopes-and-changed

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 03-per-scope-check (left for later)

- 1. minor src/pyrepnix/check.py (`_execute`): task tmp dir name sanitising can collide (`pytest@a/b` vs `pytest@a_b`); no effect today - include an index or keep a separator. (no rule) (pair review)
- 2. minor src/pyrepnix/check.py (`plan_tasks`): in a workspace with no scope having tests, repo-wide `tests = "required"` plans no pytest task and adds no `missing` entry (before: a "collected no tests" warning). Consider a warning or a missing entry. (no rule) (pair review)
- 3. minor src/pyrepnix/providers/catalog.py (`_pytest`): ignore list relies on normalised posix scope paths via startswith. (no rule) (pair review)

## story review (left for later)

- 1. minor src/pyrepnix/reporting/reporters.py (ticket 04): The GitHub annotation title now keeps a literal comma (title=pytest (tests, packages/a)) while file/line/col values still escape commas as %2C. GitHub splits workflow-command properties on commas, so the title is probably cut at "(tests" and " packages/a)" is read as a stray property. Open question. Option A: keep the literal comma (matches spec.md and the product owner's ruling), accepting a possibly cut title. Option B: emit %2C in the title and relax the acceptance test. Spec and ruling say A, so no action unless the owner wants B. (no rule) (feature review)
- 2. minor src/pyrepnix/check.py (ticket 04): the per-task temp folder name is re.sub(r"[^\w.-]", "_", task.id), so scopes packages/a and packages_a would share one temp dir when run in parallel. Unusual layout; use a counter or a hash in the folder name. (no rule) (feature review)
- 1. minor src/pyrepnix/reporting/reporters.py (ticket 04): render_markdown appends ` (<scope>)` only inside the `if loc` branch, so a scoped finding with no file shows no scope in its Markdown line - append the scope tag outside the location branch if finding lines should always name the scope. (no rule) (feature review)

## 05-git-changed-files (left for later)

- 1. minor src/pyrepnix/repository/changes.py: `git diff ... {base}...HEAD` has no trailing `--`. If a verified base also names a file in the tree, git stops with an ambiguity error. That fails safe (a ChangedFilesError), but it is a spurious failure. Append `--` after the revision range. (no rule) (pair review)
- 2. minor src/pyrepnix/repository/changes.py: run_command truncates stdout at 8 MiB (MAX_OUTPUT). A NUL-separated list cut at that limit would silently drop changed paths. Unrealistic for file-name lists, but a length guard that raises would close it. (no rule) (pair review)
- 3. minor src/pyrepnix/repository/changes.py: git inherits the caller's environment (GIT_DIR, GIT_*) and a repository's own config (core.fsmonitor, hooks), and either can run code or point git at another tree. Outside the ticket's stated boundary (base); inherent to running git in an untrusted checkout. Consider noting it in the risks. (no rule) (pair review)
- 4. minor src/pyrepnix/repository/changes.py: a renamed file only returns its new path, so the old path's scope is not marked changed. Ticket 06 should know this, or pass --no-renames. (no rule) (pair review)

## 06-check-changed (left for later)

- 1. minor src/pyrepnix/check.py plan_tasks: `affected`/`kept` rely on `affected is not None` implying `narrow`; compute both in one `if narrow:` block. (no rule) (pair review)
- 2. minor src/pyrepnix/check.py _changed_paths: "./" prefix for dash-leading paths is correct (regression test exists); no change needed. (no rule) (pair review)

## feature review (left for later)

- 1. minor src/pyrepnix/check.py (ticket 06): in `plan_tasks`, `affected` is built from the raw `changed` list while `kept` is filtered by `ctx.has_file`; a deleted or unwalked file inside a member still marks that member's pytest as affected. Build `affected` from `kept`. (rule: spec.md Story 4) (feature review)
- 2. minor src/pyrepnix/check.py (ticket 03): temp dir names via re.sub can collide for `a/b` vs `a_b`. In followups.md. (no rule) (feature review)
- 3. minor src/pyrepnix/reporting/reporters.py (ticket 04): Markdown scope tag only when the finding has a location. In followups.md. (no rule) (feature review)
- 4. minor src/pyrepnix/repository/changes.py (ticket 05): `{base}...HEAD` has no trailing `--`; renames report only the new path. In followups.md. (no rule) (feature review)
