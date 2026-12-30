# Diagnostic safety

PyRepnix keeps provider input and external command arguments intact for execution and parsing. Report rendering sanitizes common credential patterns, including authentication URLs, bearer tokens, credential assignments, secret command flags, and sufficiently long values from recognizably named environment variables.

Text, Markdown, JSON, SARIF and GitHub Actions annotations use the shared sanitizer. JSON and SARIF are sanitized before encoding to preserve valid structure, and annotations are sanitized before escaping. Redaction is best effort because arbitrary strings cannot always be recognized as credentials. Review reports before sharing them outside the repository.

External commands run without a shell and receive closed standard input. Their stdout and stderr are drained concurrently, retaining at most 8 MiB of each stream. When a command exceeds its configured timeout, PyRepnix terminates its process group on POSIX. On Windows, PyRepnix attempts to terminate its process tree with the OS-provided taskkill utility, falling back to terminating the parent. Timeout diagnostics retain the available output and mark the execution incomplete.
