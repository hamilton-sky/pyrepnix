# Show scopes and skipped providers in every check report format

Type: task
Status: resolved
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

**Built**: `src/pyrepnix/reporting/reporters.py` (scope tag in text, SARIF, GitHub, Markdown; scoped missing-required line; skipped messages always shown); `tests/test_outputs.py` (3 new tests; a `HealthRun` built over `detect_repository(repo.root)`).

**Proof**:
- `python -m pytest tests/test_outputs.py -q` printed `11 passed` (it failed first at the test-only commit: 2 failed).
- `python -m pytest -q` printed `137 passed`.
- `ruff check . && ruff format --check .` clean; `mypy` printed `Success: no issues found in 27 source files`; `pyrepnix check` printed `Result: healthy — 0 findings`.
- Single-package regression: `test_single_package_reports_have_no_scope` passes (no `[`, no `properties`, no `Scope` column; GitHub title stays `pytest (tests)`).

**Decisions**:
- GitHub title puts the scope inside the parentheses, joined with `, ` (escaped to `%2C` in the property), as the ticket says.
- Missing entries split on the first `@`; the scope path is printed as is.
- Markdown empty scope cell renders as `|  |`.

**Shortcuts taken**: none.

**For later tickets**: ticket 06 can set `status="skipped"` with a `message` on a scoped result and text output shows it without `--details`. A skipped result's message prints up to 4 lines. Markdown `## name` sections do not list skipped results (unchanged).

## Review findings (round 1, checkpoint, acceptance tests)

the acceptance tests its `Acceptance:` line maps to it fail at the checkpoint, with every ticket since the last one built.

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python -m pytest plans/scopes-and-changed/acceptance/test_story_2_configure_a_scope.py plans/scopes-and-changed/acceptance/test_story_3_tests_per_package.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

............F.........F..                                                [100%]
=================================== FAILURES ===================================
________________________ test_bad_mode_in_scope_exits_2 ________________________

workspace = <helpers.Repo object at 0x7f940d844050>
capsys = <_pytest.capture.CaptureFixture object at 0x7f940d846b30>

    def test_bad_mode_in_scope_exits_2(workspace, capsys) -> None:
        append(workspace, "pyproject.toml", '\n[tool.pyrepnix.scopes."packages/a"]\ncategories = { tests = "maybe" }\n')
        code, _, err = workspace.run(capsys, "check")
        assert code == 2
>       assert err.startswith("pyrepnix: invalid configuration: Category 'tests' mode must be one of off, optional")
E       assert False
E        +  where False = <built-in method startswith of str object at 0x7f940d7a2b80>("pyrepnix: invalid configuration: Category 'tests' mode must be one of off, optional")
E        +    where <built-in method startswith of str object at 0x7f940d7a2b80> = "pyrepnix: invalid configuration: Category 'tests' mode must be one of required, optional, off.\n".startswith

plans/scopes-and-changed/acceptance/test_story_2_configure_a_scope.py:145: AssertionError
__________________ test_github_annotation_title_carries_scope __________________

workspace = <helpers.Repo object at 0x7f940d8869d0>
capsys = <_pytest.capture.CaptureFixture object at 0x7f940d884850>

    def test_github_annotation_title_carries_scope(workspace, capsys) -> None:
        workspace.tool("pytest", by_cwd={"packages/a": (A_FAIL, 1)})
        code, out, _ = workspace.run(capsys, "check", "--format", "github")
        assert code == 1
>       assert "title=pytest (tests, packages/a)" in out
E       AssertionError: assert 'title=pytest (tests, packages/a)' in '::error file=packages/a/tests/test_pkg_a.py,title=pytest (tests%2C packages/a)::tests/test_pkg_a.py::test_ok: assert False\n'

plans/scopes-and-changed/acceptance/test_story_3_tests_per_package.py:98: AssertionError
=========================== short test summary info ============================
FAILED plans/scopes-and-changed/acceptance/test_story_2_configure_a_scope.py::test_bad_mode_in_scope_exits_2
FAILED plans/scopes-and-changed/acceptance/test_story_3_tests_per_package.py::test_github_annotation_title_carries_scope
2 failed, 23 passed in 2.70s

## Ask: po

Acceptance `test_story_2_configure_a_scope.py::test_bad_mode_in_scope_exits_2` expects stderr to start with `pyrepnix: invalid configuration: Category 'tests' mode must be one of off, optional`. The message comes from `src/pyrepnix/config/settings.py:90` (`', '.join(MODES)`, MODES = required, optional, off) and `tests/test_detect_and_config.py:86` matches `mode must be one of`. spec.md does not state the order or wording of this message, and the file is outside this ticket's `Touches:` (reporters.py, test_outputs.py). Same failure noted in learnings (02).

Fixed in this round: acceptance `test_github_annotation_title_carries_scope` (title now keeps a literal comma, `title=pytest (tests, packages/a)`, as spec.md line 42 shows; trade-off: GitHub's parser may cut the title at the comma). `test_outputs.py` updated to match.

Options: (a) po confirms the order `off, optional, required` (or similar) so the message in settings.py is changed in a ticket that touches it; (b) po drops/relaxes that acceptance test, since the existing wording is valid. I lean to (b) or (a) via a new small ticket; this ticket cannot do it.

## Consulted (po)

**Question:**

Acceptance `test_story_2_configure_a_scope.py::test_bad_mode_in_scope_exits_2` expects stderr to start with `pyrepnix: invalid configuration: Category 'tests' mode must be one of off, optional`. The message comes from `src/pyrepnix/config/settings.py:90` (`', '.join(MODES)`, MODES = required, optional, off) and `tests/test_detect_and_config.py:86` matches `mode must be one of`. spec.md does not state the order or wording of this message, and the file is outside this ticket's `Touches:` (reporters.py, test_outputs.py). Same failure noted in learnings (02).

Fixed in this round: acceptance `test_github_annotation_title_carries_scope` (title now keeps a literal comma, `title=pytest (tests, packages/a)`, as spec.md line 42 shows; trade-off: GitHub's parser may cut the title at the comma). `test_outputs.py` updated to match.

Options: (a) po confirms the order `off, optional, required` (or similar) so the message in settings.py is changed in a ticket that touches it; (b) po drops/relaxes that acceptance test, since the existing wording is valid. I lean to (b) or (a) via a new small ticket; this ticket cannot do it.

**Answer:**

Option (b). The test is wrong. Keep the existing message in settings.py as it is. The tester should relax the assertion to the part spec.md supports: `pyrepnix: invalid configuration: Category 'tests' mode must be one of`. Do not add a settings.py ticket. Builder: leave settings.py alone, and keep the title fix (`pytest (tests, packages/a)`), which matches spec.md line 42.

The product owner ruled the test wrong: leave it failing and finish the rest. The tester changes it once this ticket is resolved.

## Answer (round 2)

**Built**: no code change this round; the GitHub title fix (`title=pytest (tests, packages/a)`, literal comma) from round 1 is in `src/pyrepnix/reporting/reporters.py` and `tests/test_outputs.py`.

**Proof**: `python -m pytest tests/test_outputs.py -q` printed `11 passed`; `python -m pytest -q` printed `137 passed`; ruff, format, mypy and `pyrepnix check` clean; acceptance run printed `1 failed, 24 passed` (only `test_bad_mode_in_scope_exits_2`).

**Review fixes**: `test_github_annotation_title_carries_scope` now passes. `test_bad_mode_in_scope_exits_2` still fails by design: the po ruled the test wrong (option b) and said to leave `settings.py` alone; the tester relaxes it after this ticket is resolved.

**Shortcuts taken**: none.
