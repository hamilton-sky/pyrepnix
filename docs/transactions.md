# Setup recovery

Setup checks the planned hashes and rejects symbolic links and non-regular files
at the tracked paths before making changes. It takes in-memory byte and mode
snapshots of `pyproject.toml`, `uv.lock`, `poetry.lock`, `pdm.lock`,
`Pipfile`, `Pipfile.lock`, and `hatch.toml`, including absent files.

On installer failure, timeout, or interrupt, setup restores its own unchanged
configuration edits. When the project file still matches the expected state,
it also restores changed or removed dependency files for the active package manager
and removes newly created dependency files for that manager. Before replacing
a changed file, setup saves its observed post-installer state in a private
temporary directory outside the repository and prints the recovery path. If the
backup fails, that file is preserved. Other package managers’ files are preserved. If the project file diverges from that state, changes from
the installer and other processes cannot reliably be distinguished, so setup
preserves those dependency files for manual review and saves their original
states in private recovery directories with reported paths. The error reports paths
that need review. Recovery also checks that each file still matches the
observed state before replacing or removing it.

Setup checks that the resulting project TOML is valid, planned configuration
values are present, and managed files remain intact before reporting success.

Recovery applies to the documented repository files during the running setup
process. Installed packages, changes elsewhere in the virtual environment,
other installer side effects, abrupt process termination, and simultaneous
external modifications during filesystem operations are outside its guarantees.
Avoid running package managers or editing tracked files concurrently with setup.
