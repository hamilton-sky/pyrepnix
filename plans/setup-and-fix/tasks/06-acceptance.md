# Run the bar end to end

Type: task
Status: resolved
Blocked by: 01, 02, 03, 04, 05
Test first: no
Level: 1

Run the bar from map.md on pyrepnix itself and record the results under Answer: `python -m pytest`, `pyrepnix check`, the fixture round trip (`python -m pytest tests/test_setup_apply.py -q -k round_trip`): the bar and nothing more. Lint and Typecheck already run after every ticket. Write each command and its exit code in the Answer, then resolve the ticket even if a command fails; a failure is described there for the user.

## Not in this ticket

- Fixing anything a command reports; a failure goes in the Answer.
- Running the acceptance tests; the conductor runs them once every ticket is resolved.

## Done when

- `python -m pytest` exits 0.
- `pyrepnix check` exits 0 and prints `Result: healthy`.
- `python -m pytest tests/test_setup_apply.py -q -k round_trip` prints `1 passed`.
- The Answer lists every command above with its exit code.

```check
$ python -m pytest
prints passed
$ pyrepnix check
prints Result: healthy
$ python -m pytest tests/test_setup_apply.py -q -k round_trip
prints 1 passed
```

## Reference

- map.md § Destination (the bar)

## Answer


- **Built**: nothing; this ticket only runs the bar.
- **Proof**:
  - `python -m pytest` exit 0 (112 passed in 2.41s).
  - `pyrepnix check` exit 0, printed `Result: healthy - 0 findings`.
  - `python -m pytest tests/test_setup_apply.py -q -k round_trip` exit 0, printed `1 passed, 18 deselected`.
- **Decisions**: none.
- **Shortcuts taken**: none.
- **For later tickets**: none.
