# Eval verdict: scopes-and-changed

Fill in after the run, then run `feature-flow eval scopes-and-changed` again. One answer after each colon.

plan: right
hand-fixes: 2
would-use-again: yes
minutes-of-your-time: 0
note: Run in auto mode; the orchestrator answered for the user. Hand fixes after DONE: GitHub annotation titles escape commas as %2C again (the builder had kept a literal comma to match the spec example, which GitHub would split on), and a trailing -- after base...HEAD in git diff. Three acceptance tests were ruled wrong by the po (test asked for more than spec.md).

## Catches

Each check that sent work back. Answer real (a true problem) or false (a false alarm).

03 GUARD-FAIL 1: real
04 ACCEPT-GATE-FAIL 1: false
05 GUARD-FAIL 1: real
06 ACCEPT-GATE-FAIL 1: false
06 VERDICT-FAIL 1: real
accept ACCEPT-FAIL 1: false
