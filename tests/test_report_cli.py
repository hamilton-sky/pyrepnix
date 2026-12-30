import json
import re

from pyrepnix.cli import main


def test_export_editor_and_match_real_cli(repo, capsys):
    assert main(["editor", "vscode"]) == 0
    task = json.loads(capsys.readouterr().out)["tasks"][0]
    assert task["type"] == "process"
    repo.tool(
        "ruff",
        stdout=json.dumps(
            [
                {
                    "filename": "src/demo/app.py",
                    "code": "F401",
                    "message": "unused import",
                    "location": {"row": 2, "column": 3},
                }
            ]
        ),
        exit_code=1,
    )
    assert main(["-C", str(repo.root), *task["args"], "lint"]) == 1
    out = capsys.readouterr().out
    match = re.search(task["problemMatcher"]["pattern"]["regexp"], out, flags=re.MULTILINE)
    assert match and match.groups()[:3] == ("src/demo/app.py", "2", "3")
    assert "unused import" in match.group(5)


def test_export_html(repo, capsys):
    repo.tool("ruff", stdout="[]")
    report = repo.root / "report.html"
    assert main(["-C", str(repo.root), "check", "lint", "--format", "html", "--output", str(report)]) == 0
    assert "<!doctype html>" in report.read_text().lower()
    assert not capsys.readouterr().out
