# Learnings: setup-and-fix

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

- (01) Fake tools in `.venv/bin` count as installed for detect(); to test an inactive provider drop its dependency, its `[tool.*]` section and its fake. `ruff format` is needed on edited files (line length 120).
- (02) `tests/conftest.py` repo has no lock file, so its env manager is `pip` with a venv; write `uv.lock` etc. to test other managers.
- (03) A test fake installer must be written inside the test file and put in `.venv/bin`; pip repos need a fake `python` there (installer resolves only from `ctx.venv_bin`).
- (04) Tests save a plan outside the repo (`repo.root.parent`) so the snapshot checks do not see it.
(04) Acceptance `test_happy_path.py::test_setup_happy_path_on_a_terminal` expects `Done.` in apply output, which setup does not print; it fails independently of ticket 04.
