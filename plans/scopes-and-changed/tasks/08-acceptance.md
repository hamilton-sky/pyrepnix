# Run the bar end to end

Type: task
Status: open
Blocked by: 01, 02, 03, 04, 05, 06, 07
Test first: no
Level: 1

Run the bar from map.md on pyrepnix itself and record the results under Answer: `python -m pytest`, `pyrepnix check`, and the workspace bar test (`python -m pytest tests/test_check_changed.py -q -k bar`): the bar and nothing more. Lint and Typecheck already run after every ticket. Write each command and its exit code in the Answer, then resolve the ticket even if a command fails; a failure is described there for the user.

## Not in this ticket

- Fixing anything a command reports; a failure goes in the Answer.
- Running the acceptance tests; the conductor runs them once every ticket is resolved.

## Done when

- `python -m pytest` exits 0.
- `pyrepnix check` exits 0 and prints `Result: healthy`.
- `python -m pytest tests/test_check_changed.py -q -k bar` prints `1 passed`.
- The Answer lists every command above with its exit code.

```check
$ python -m pytest
prints passed
$ pyrepnix check
prints Result: healthy
$ python -m pytest tests/test_check_changed.py -q -k bar
prints 1 passed
needs git on the PATH
```

## Reference

- map.md § Destination (the bar)

## Answer
