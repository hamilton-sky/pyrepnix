# Browser checks

PyRepnix can run three independent categories of project-owned pytest-playwright
suites. Each category is opt-in and takes explicit repository-relative test files
or directories.

```toml
[tool.pyrepnix.browser]
engine = "chromium"
interactions = ["tests/browser/test_interactions.py"]
visual-regression = ["tests/browser/test_screenshots.py"]
runtime-accessibility = ["tests/browser/test_accessibility.py"]
```

In a standalone `pyrepnix.toml` file, use `[browser]` as the table name.
Supported engines are Chromium, Firefox and WebKit. The default is Chromium.

Add `pytest-playwright` to the project's development dependencies and provision
the corresponding browser in that project's Python environment (for example,
`python -m playwright install chromium`). PyRepnix does not install browsers,
start application servers or fetch external sites. Fixtures in the project can
start services or load local pages as appropriate.

```bash
pyrepnix check interactions
pyrepnix check visual-regression
pyrepnix check runtime-accessibility
```

Each provider executes its own configured paths. The suites supply the
interaction assertions, screenshot comparison strategy and reference images,
or runtime accessibility assertions. A project can use additional pytest
plugins or its own assertion helpers. For example, an interaction test can
exercise a local page through Playwright's `page` fixture.

```python
def test_button(page):
    page.set_content("<button onclick=\"this.textContent='Done'\">Click</button>")
    page.get_by_role("button", name="Click").click()
    assert page.get_by_role("button", name="Done").is_visible()
```

PyRepnix requires evidence of a non-skipped test call that consumed a real
Playwright browser, browser context or page fixture. Missing browsers, an empty
or all-skipped suite, setup failures, or a passing suite without browser fixture
evidence result in incomplete execution. Browser assertion failures are
attributed to their respective provider and category.

Browser checks run fresh even when result caching is enabled. PyRepnix stores
its reports and Playwright artifacts in a private temporary directory and
removes them after the run. It clears ambient pytest addopts, including implicit
test selection and snapshot update flags. Project tests should compare existing
visual baselines, and baseline creation or updates should occur in a separate
project workflow. The category uses the configured test execution timeout.
