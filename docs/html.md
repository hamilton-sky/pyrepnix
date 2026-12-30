# Offline HTML report

Generate a standalone report from your usual check command.

```sh
pyrepnix check --format html --output report.html
```

Open the report in a web browser to review the run summary, checks grouped by
scope, individual findings and remediation advice. Expand or collapse check
details without JavaScript. Print the report using your browser's print dialog.

Use `--only-new` to show new findings when working with a baseline. The
run status, exit code and baseline totals still describe the entire check.
Missing required checks and incomplete evidence remain visible.

The report uses embedded CSS and can be opened offline. Provider text is
redacted with the usual report redaction rules and escaped before rendering.
Documentation URLs appear as plain text.
