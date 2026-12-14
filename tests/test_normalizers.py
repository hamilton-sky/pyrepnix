from __future__ import annotations

import json

from pyrepnix.providers import normalizers as n

ROOT = "/repo"


def test_ruff_json() -> None:
    out = json.dumps(
        [
            {
                "code": "F401",
                "message": "`os` imported but unused",
                "filename": "/repo/src/a.py",
                "location": {"row": 1, "column": 8},
                "url": "https://docs.astral.sh/ruff/rules/unused-import",
            }
        ]
    )
    [finding] = n.ruff_check(out, ROOT)
    assert finding.file == "src/a.py"
    assert (finding.line, finding.column) == (1, 8)
    assert finding.rule_id == "ruff/F401"
    assert finding.category == "lint"


def test_ruff_format_old_and_new_output() -> None:
    from pyrepnix.providers.catalog import RUFF_FORMAT_PATTERNS

    old = "Would reformat: src/a.py\n1 file would be reformatted"
    new = "unformatted: File would be reformatted\n --> src/b.py:3:1\n"
    concise = "src/c.py:1:1: unformatted: File would be reformatted\n"
    files = [
        f.file
        for text in (old, new, concise)
        for f in n.reformat_lines("ruff-format", text, RUFF_FORMAT_PATTERNS, ROOT, "x")
    ]
    assert files == ["src/a.py", "src/b.py", "src/c.py"]


def test_mypy_text() -> None:
    out = (
        'src/a.py:3:5: error: Incompatible return value type (got "int", expected "str")  [return-value]\n'
        "src/a.py:3:5: note: this is a note\n"
        "src/b.py:10: error: Name 'x' is not defined  [name-defined]\n"
    )
    findings = n.mypy(out, ROOT)
    assert [f.rule_id for f in findings] == ["mypy/return-value", "mypy/name-defined"]
    assert findings[0].column == 5 and findings[1].column is None


def test_pytest_failures() -> None:
    out = (
        "F.\n=== short test summary info ===\n"
        "FAILED tests/test_a.py::test_x - assert 1 == 2\nERROR tests/test_b.py::test_y\n"
    )
    findings = n.pytest(out, ROOT)
    assert [f.type for f in findings] == ["test-failure", "test-error"]
    assert findings[0].file == "tests/test_a.py"


def test_pylint_maps_duplicate_code_to_duplication() -> None:
    out = json.dumps(
        [
            {
                "type": "convention",
                "symbol": "missing-docstring",
                "message-id": "C0114",
                "message": "x",
                "path": "a.py",
                "line": 1,
                "column": 0,
            },
            {
                "type": "refactor",
                "symbol": "duplicate-code",
                "message-id": "R0801",
                "message": "Similar lines",
                "path": "b.py",
                "line": 1,
                "column": 0,
            },
        ]
    )
    lint, dup = n.pylint(out, ROOT)
    assert lint.category == "lint" and lint.severity == "info"
    assert dup.category == "duplication"


def test_bandit_severity() -> None:
    out = json.dumps(
        {
            "results": [
                {
                    "filename": "src/a.py",
                    "line_number": 4,
                    "col_offset": 0,
                    "test_id": "B602",
                    "test_name": "subprocess_popen_with_shell_equals_true",
                    "issue_text": "shell=True",
                    "issue_severity": "HIGH",
                }
            ]
        }
    )
    [finding] = n.bandit(out, ROOT)
    assert finding.severity == "error" and finding.column == 1


def test_pip_audit_both_shapes() -> None:
    dep = {"name": "jinja2", "version": "2.0", "vulns": [{"id": "PYSEC-1", "fix_versions": ["3.1.4"]}]}
    for payload in ({"dependencies": [dep], "fixes": []}, [dep]):
        [finding] = n.pip_audit(json.dumps(payload), ROOT)
        assert "fixed in 3.1.4" in finding.message


def test_vulture_text() -> None:
    out = "src/a.py:12: unused function 'helper' (60% confidence)\nsrc/a.py:3: unused import 'os' (90% confidence)\n"
    findings = n.vulture(out, ROOT)
    assert [f.type for f in findings] == ["unused-function", "unused-import"]


def test_gitleaks_actionlint_codespell() -> None:
    [secret] = n.gitleaks(
        json.dumps([{"RuleID": "aws-access-token", "File": "a.env", "StartLine": 2, "Description": "AWS"}]), ROOT
    )
    assert secret.category == "secrets" and secret.line == 2
    [wf] = n.actionlint(
        json.dumps(
            [{"message": "bad", "filepath": ".github/workflows/ci.yml", "line": 3, "column": 1, "kind": "syntax-check"}]
        ),
        ROOT,
    )
    assert wf.rule_id == "actionlint/syntax-check"
    [typo] = n.codespell("README.md:4: teh ==> the\n", ROOT)
    assert typo.file == "README.md" and typo.line == 4


def test_import_linter_broken_contracts() -> None:
    out = "Contracts\n---------\nLayers KEPT\nNo db in api BROKEN\n\nContracts: 1 kept, 1 broken.\n"
    [finding] = n.import_linter(out, ROOT)
    assert "No db in api" in finding.message


def test_fingerprint_ignores_message_text() -> None:
    from pyrepnix.core.models import Finding

    a = Finding("ruff", "lint", "lint-violation", "warning", "old wording", rule_id="ruff/F401", file="a.py", line=1)
    b = Finding("ruff", "lint", "lint-violation", "warning", "new wording", rule_id="ruff/F401", file="a.py", line=1)
    assert a.fingerprint == b.fingerprint and a.id != b.id
