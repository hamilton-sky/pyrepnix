# Make the acceptance tests pass, round 1

Type: task
Status: open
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
