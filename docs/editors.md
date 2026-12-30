# Editor diagnostics

Run `pyrepnix check --format editor` from your repository root to produce one diagnostic per line.

```text
src/example.py:12:5: error: Undefined name 'value'
tests/test_example.py:8:1: warning: Missing test annotation
```

Locations are relative to the repository, with one-based line and column numbers. Missing or invalid locations point to an applicable project configuration file at line 1, column 1 (or `pyproject.toml` as a fallback). Required check failures and checks that could not complete also produce diagnostics. Messages are flattened to a single line and credentials are redacted. The usual exit codes and flags apply, including `--only-new` when using a baseline.

## VS Code

Run this command with pyrepnix installed and available on the editor's PATH.

```sh
pyrepnix editor vscode
```

Save the output as `.vscode/tasks.json`, or merge its task into an existing file. Open the repository root as the workspace, then select **Tasks: Run Task** from the command palette and choose **pyrepnix: check**. Diagnostics appear in the Problems panel and can be opened at their reported locations. If your editor uses a different environment, change the task's `command` to the corresponding pyrepnix executable.

## Vim and Neovim

Set your working directory to the repository root before running these commands in Vim or Neovim.

```vim
:set makeprg=pyrepnix\ check\ --format\ editor
:set errorformat=%f:%l:%c:\ error:\ %m,%f:%l:%c:\ warning:\ %m,%f:%l:%c:\ info:\ %m
:make
:copen
```

Use `:cnext` and `:cprev` to navigate between diagnostics.
