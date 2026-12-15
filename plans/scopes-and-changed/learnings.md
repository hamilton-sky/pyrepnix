# Learnings: scopes-and-changed

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

- (01) `detect.py` imports `scopes.py`, so `scopes.py` must not import `detect`; `_walk` does not skip hidden dirs, scopes drop `.`-parts itself.
