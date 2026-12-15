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
