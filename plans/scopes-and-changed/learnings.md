# Learnings: scopes-and-changed

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

- (01) `detect.py` imports `scopes.py`, so `scopes.py` must not import `detect`; `_walk` does not skip hidden dirs, scopes drop `.`-parts itself.
- (02) Story 2 acceptance `test_bad_mode_in_scope_exits_2` expects `one of off, optional` while the existing message is `required, optional, off`; left as is.
- (03) Fake tools in tests can log `os.getcwd()` to prove per-scope cwd (see tests/test_check_scopes.py); `Finding.fingerprint` and `id` only compute when empty, use `with_scope`.
- (04) GitHub annotation title keeps a literal comma (acceptance expects `pytest (tests, packages/a)`); po ruled `test_bad_mode_in_scope_exits_2` wrong, tester to relax it.
- (05) Git tests build repos with `subprocess.run` argv lists and must not use the `repo` fixture (it sets PATH=/nonexistent); `changed_files` includes deleted paths, ticket 06 must filter.
- (06) Fake tools run in threads, so compare argv lists sorted in tests; a fixture needs CHANGELOG.md or Release metadata gives a finding and exit 1; acceptance Story 4 bandit check reads `command[-1]` as the file.
(06) Changed paths starting with `-` get a `./` prefix in check.py so tools never read them as options.
(09) Acceptance test_root_config_change...[ruff.toml] failed once in a full run, then passed 4 times; likely flaky.
