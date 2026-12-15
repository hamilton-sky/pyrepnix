# Follow-ups: scopes-and-changed

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 03-per-scope-check (left for later)

- 1. minor src/pyrepnix/check.py (`_execute`): task tmp dir name sanitising can collide (`pytest@a/b` vs `pytest@a_b`); no effect today - include an index or keep a separator. (no rule) (pair review)
- 2. minor src/pyrepnix/check.py (`plan_tasks`): in a workspace with no scope having tests, repo-wide `tests = "required"` plans no pytest task and adds no `missing` entry (before: a "collected no tests" warning). Consider a warning or a missing entry. (no rule) (pair review)
- 3. minor src/pyrepnix/providers/catalog.py (`_pytest`): ignore list relies on normalised posix scope paths via startswith. (no rule) (pair review)
