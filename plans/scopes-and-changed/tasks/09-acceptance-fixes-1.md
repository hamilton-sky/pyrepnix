# Make the acceptance tests pass, round 1

Type: task
Status: resolved
Blocked by: —
Test first: no
Level: 2
Check: none the conductor runs the acceptance tests again once every ticket is resolved

Every ticket is resolved, but the acceptance tests fail. The tester wrote them in `plans/scopes-and-changed/acceptance/` from spec.md before the build, so they check what the product owner asked for, not how it was built. Fix the code so they pass. You may run them with `python -m pytest plans/scopes-and-changed/acceptance -q`.

If you are sure a test asks for something spec.md does not say, do not work around it, and do not change the test: the floor guard fails any change under `plans/scopes-and-changed/acceptance/`. Add a `## Ask: po` section to this ticket that names the test, what it expects and the spec.md line it disagrees with, and stop. The product owner rules on it. A test it rules wrong is left failing here and goes back to the tester once this ticket is resolved.

## Not in this ticket

- Any file under `plans/scopes-and-changed/acceptance/`.

## Done when

- `python -m pytest plans/scopes-and-changed/acceptance -q` passes, apart from tests the product owner ruled wrong in this ticket.
- commands.md's Test command passes.

## The failing run

    ...F.................................................................... [ 90%]
    ........                                                                 [100%]
    =================================== FAILURES ===================================
    _____________ test_outer_scope_pytest_run_ignores_the_inner_member _____________
    
    make_repo = <function make_repo.<locals>.factory at 0x7f5a42fe5300>
    capsys = <_pytest.capture.CaptureFixture object at 0x7f5a42f85350>
    
        def test_outer_scope_pytest_run_ignores_the_inner_member(make_repo, capsys) -> None:
            repo = _nested(make_repo)
            repo.json(capsys, "check", "--format", "json")
    >       assert pytest_calls_by_scope(repo) == [".", "packages/a", "packages/a/inner"]
    E       AssertionError: assert ['packages/a'...ages/a/inner'] == ['.', 'packag...ages/a/inner']
    E         
    E         At index 0 diff: 'packages/a' != '.'
    E         Right contains one more item: 'packages/a/inner'
    E         Use -v to get more diff
    
    plans/scopes-and-changed/acceptance/test_edge_cases.py:65: AssertionError
    =========================== short test summary info ============================
    FAILED plans/scopes-and-changed/acceptance/test_edge_cases.py::test_outer_scope_pytest_run_ignores_the_inner_member
    1 failed, 79 passed in 8.58s

## Answer

**Built**: no code changed. The only failing acceptance test, `test_outer_scope_pytest_run_ignores_the_inner_member`, was ruled wrong by the product owner (see Consulted), so it is left failing for the tester.

**Proof**:
- `python -m pytest plans/scopes-and-changed/acceptance -q`: three fresh runs gave `1 failed, 79 passed`, the one failure being the po-ruled test. (One earlier run also failed `test_root_config_change_affects_every_scope_and_runs_everything[ruff.toml]`; it passed alone and in the next three runs, so it looks flaky.)
- `pyrepnix check`: `Result: healthy - 0 findings`, exit 0.

**Decisions**: followed the po ruling, left the code and the test alone.

**Shortcuts taken**: none.

**For later tickets**: the tester must relax `test_outer_scope_pytest_run_ignores_the_inner_member` (drop the `.` expectation and the root `--ignore` assertion, or add a root test file to `_nested`). The ruff.toml root-config test failed once in a full run (not reproducible in 4 later runs); the tester or reviewer may want to check it for ordering or timing flakiness.

## Ask: po

Test: `plans/scopes-and-changed/acceptance/test_edge_cases.py::test_outer_scope_pytest_run_ignores_the_inner_member` (line 65).

It expects: in the `_nested` fixture (root has no test file, `packages/a` and `packages/a/inner` each have tests), the pytest calls by scope are `[".", "packages/a", "packages/a/inner"]`, and the root run passes `--ignore=packages/a`. The code gives `["packages/a", "packages/a/inner"]`: no root run.

Where spec.md disagrees: Story 3 line 39 says "one `pytest` result per scope with `hasTests` true"; line 19 defines `hasTests` as a test file in the scope and not inside a nested member; the Edge cases row "Root pytest run in a workspace collects no tests" says "Root has `hasTests` false, so no root pytest task". The `_nested` fixture writes no root test file, so the root has `hasTests` false and spec.md says no root pytest run. The code (check.py:154-156, scopes.py:101-102, tests/test_scopes.py:72) follows the spec.

Checked: the other 79 acceptance tests pass. The fixture `_nested` writes no `tests/` under the root. Options: (a) rule the test wrong (fixture needs a root test file or the expectation drops "."), leave it failing and return it to the tester; (b) change the spec so the root always runs pytest, which contradicts the edge case row.

## Consulted (po)

**Question:**

Test: `plans/scopes-and-changed/acceptance/test_edge_cases.py::test_outer_scope_pytest_run_ignores_the_inner_member` (line 65).

It expects: in the `_nested` fixture (root has no test file, `packages/a` and `packages/a/inner` each have tests), the pytest calls by scope are `[".", "packages/a", "packages/a/inner"]`, and the root run passes `--ignore=packages/a`. The code gives `["packages/a", "packages/a/inner"]`: no root run.

Where spec.md disagrees: Story 3 line 39 says "one `pytest` result per scope with `hasTests` true"; line 19 defines `hasTests` as a test file in the scope and not inside a nested member; the Edge cases row "Root pytest run in a workspace collects no tests" says "Root has `hasTests` false, so no root pytest task". The `_nested` fixture writes no root test file, so the root has `hasTests` false and spec.md says no root pytest run. The code (check.py:154-156, scopes.py:101-102, tests/test_scopes.py:72) follows the spec.

Checked: the other 79 acceptance tests pass. The fixture `_nested` writes no `tests/` under the root. Options: (a) rule the test wrong (fixture needs a root test file or the expectation drops "."), leave it failing and return it to the tester; (b) change the spec so the root always runs pytest, which contradicts the edge case row.

**Answer:**

The test is wrong, so the code stays as it is. The spec says a scope with `hasTests` false gets no pytest run, and the `_nested` root has no test file, so `hasTests` is false there.

The tester should change `test_outer_scope_pytest_run_ignores_the_inner_member` in one of two ways:
- **Drop the root expectation (my pick).** Make line 65 expect `["packages/a", "packages/a/inner"]`, and remove the `--ignore=packages/a` assertion on the `.` call (line 69). The assertions that matter for this edge case stay: the `packages/a` run has exactly one `--ignore=` ending in `inner`, and `packages/a/inner` has none.
- **Give the root a test file.** Add a root `tests/test_root.py` to `_nested`. Then the root run exists and `--ignore=packages/a` is a fair expectation.

Do not change the spec so the root always runs pytest. That would contradict the edge-case row.

The product owner ruled the test wrong: leave it failing and finish the rest. The tester changes it once this ticket is resolved.
