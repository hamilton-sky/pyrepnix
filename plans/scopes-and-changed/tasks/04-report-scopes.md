# Show scopes and skipped providers in every check report format

Type: task
Status: open
Blocked by: 03
Test first: yes
Level: 2
Story: scopes
Acceptance: python -m pytest plans/scopes-and-changed/acceptance/test_story_2_configure_a_scope.py plans/scopes-and-changed/acceptance/test_story_3_tests_per_package.py -q
Touches: src/pyrepnix/reporting/reporters.py, tests/test_outputs.py

In `src/pyrepnix/reporting/reporters.py`, show a scope wherever a location is shown, and only when one is set (single-package output must not change by a byte):

- `render_check`: a result with `scope` is named `<name> [<scope>]`; a finding line with a scope prints ` [<scope>]` right after its location. Messages of `skipped` results print like those of `error` results (always, not only with `--details`), so `--changed` (ticket 06) can say why a provider did not run.
- `render_sarif`: a finding with a scope gets `"properties": {"scope": <scope>}` on its result.
- `render_github`: the title becomes `<provider> (<category>, <scope>)` when the finding has a scope; an error result with a scope says it too.
- `render_markdown`: when any result has a scope, the results table gains a `Scope` column (empty cell when none) and each finding line ends its location with ` (<scope>)`; otherwise the table is unchanged.
- Missing-required entries of the form `<category>@<scope>` (from ticket 03) print as `✘ <Category label> is required in <scope> but has no active provider. Run `pyrepnix audit`.` in text; plain category ids print as today.

## Not in this ticket

- Producing scopes or skipped results (tickets 03 and 06).
- Scopes in the audit Markdown report (not in scope).

## Done when

- `tests/test_outputs.py` gains tests, on a `HealthRun` built in the test (or a workspace fixture), proving each bullet above: text result name and finding tag, a `skipped` result's message shown without `--details`, SARIF `properties.scope`, the GitHub title, the Markdown Scope column, and the scoped missing-required line; and that the single-package `repo` fixture's text, SARIF, GitHub and Markdown output contain no `[`-scope tag, `properties` key or `Scope` column. `python -m pytest tests/test_outputs.py -q` passes.
- All existing tests still pass: `python -m pytest -q`.

```check
$ python -m pytest tests/test_outputs.py -q
prints passed
$ python -m pytest -q
prints passed
```

## Reference

- spec.md § Story 3, § Story 4 (skipped), § Interfaces
- `src/pyrepnix/reporting/reporters.py` (`_location`, `render_check`, `render_sarif`, `render_github`, `render_markdown`)

## Answer
