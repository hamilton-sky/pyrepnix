# Python quality result cache

Use `--cache` with an enabled Python quality check to reuse completed local source analysis. Complexity, duplicate-block and import-cycle checks support this option alongside Ruff and the existing static regression checks.

The cache fingerprints the selected Python source filenames and file contents, scope attribution, provider and severity settings, and PyRepnix and Python versions. Complexity and duplicate-block checks also include their respective configured thresholds. Edits to selected sources, changes in source membership and changes to relevant settings invalidate an entry. Unrelated documentation edits can reuse a previous result.

Symlinked sources, sources outside the repository, oversized snapshots, analysis failures and incomplete duplicate-block analysis bypass reuse. Verification and baseline maintenance require fresh execution. Findings from cached checks undergo current baseline classification.

See [execution](execution.md#opt-in-result-cache) for cache storage and reporting details.
