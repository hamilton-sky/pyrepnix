# Make the acceptance tests pass, round 1

Type: task
Status: resolved
Blocked by: —
Test first: no
Level: 2
Check: none the conductor runs the acceptance tests again once every ticket is resolved

Every ticket is resolved, but the acceptance tests fail. The tester wrote them in `plans/setup-and-fix/acceptance/` from spec.md before the build, so they check what the product owner asked for, not how it was built. Fix the code so they pass. You may run them with `python -m pytest plans/setup-and-fix/acceptance -q`.

If you are sure a test asks for something spec.md does not say, do not work around it, and do not change the test: the floor guard fails any change under `plans/setup-and-fix/acceptance/`. Add a `## Ask: po` section to this ticket that names the test, what it expects and the spec.md line it disagrees with, and stop. The product owner rules on it. A test it rules wrong is left failing here and goes back to the tester once this ticket is resolved.

## Not in this ticket

- Any file under `plans/setup-and-fix/acceptance/`.

## Done when

- `python -m pytest plans/setup-and-fix/acceptance -q` passes, apart from tests the product owner ruled wrong in this ticket.
- commands.md's Test command passes.

## The failing run

    ..................F..................................................... [ 68%]
    .................................                                        [100%]
    =================================== FAILURES ===================================
    _____________________ test_setup_happy_path_on_a_terminal ______________________
    
    cli = <function cli.<locals>.run at 0x7f439ac50cc0>
    repo = <setup_fix_support.Repo object at 0x7f439acba8e0>
    
        def test_setup_happy_path_on_a_terminal(cli, repo):
            repo.tool("uv", installs=True)
            before = repo.snapshot()
            preview = cli(repo.root, "setup", "--plan")
            assert preview.code == 0, preview.text
            assert "uv add --dev" in preview.out
            assert repo.snapshot() == before
        
            applied = cli(repo.root, "setup", terminal="y")
            assert applied.code == 0, applied.text
            assert "Apply this plan? [y/N]" in applied.text
    >       assert "Done." in applied.out
    E       AssertionError: assert 'Done.' in 'pyrepnix setup plan  /tmp/pytest-of-root/pytest-149/test_setup_happy_path_on_a_ter0/repo\nEnvironment: uv\nPackages: ... this plan? [y/N] Added to pyproject.toml: [tool.mypy], [tool.ruff.format]\nInstalled: mypy, ruff, pytest, pip-audit\n'
    E        +  where 'pyrepnix setup plan  /tmp/pytest-of-root/pytest-149/test_setup_happy_path_on_a_ter0/repo\nEnvironment: uv\nPackages: ... this plan? [y/N] Added to pyproject.toml: [tool.mypy], [tool.ruff.format]\nInstalled: mypy, ruff, pytest, pip-audit\n' = Result(code=0, out='pyrepnix setup plan  /tmp/pytest-of-root/pytest-149/test_setup_happy_path_on_a_ter0/repo\nEnvironm...n? [y/N] Added to pyproject.toml: [tool.mypy], [tool.ruff.format]\nInstalled: mypy, ruff, pytest, pip-audit\n', err='').out
    
    plans/setup-and-fix/acceptance/test_happy_path.py:24: AssertionError
    =========================== short test summary info ============================
    FAILED plans/setup-and-fix/acceptance/test_happy_path.py::test_setup_happy_path_on_a_terminal
    1 failed, 104 passed in 4.10s

## Answer

Built: `src/pyrepnix/setup.py` (`apply_plan` prints `Done.` before returning 0 on the success path).

Proof: `python -m pytest plans/setup-and-fix/acceptance tests/test_setup_apply.py -q` printed `124 passed`. `pyrepnix check` printed `Result: healthy - 0 findings`, exit 0.

Decisions: `Done.` prints after the manual steps, so it also appears on the manual-install path; spec line 68 only shows the uv path, and it ends the run either way. Refusal, declined and nothing-to-add paths are unchanged.

Shortcuts taken: none.

For later tickets: none.
