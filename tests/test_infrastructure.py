from __future__ import annotations

import json
from pathlib import Path

import pytest

from pyrepnix.audit import run_audit
from pyrepnix.check import run_check
from pyrepnix.config.settings import Config
from pyrepnix.planning import plan_tasks
from pyrepnix.providers.infrastructure import checkov, trivy
from pyrepnix.repository.detect import detect_repository


def checkov_report(*items: dict) -> str:
    return json.dumps(
        {
            "check_type": "terraform",
            "results": {"failed_checks": items},
            "summary": {"failed": len(items), "parsing_errors": 0},
        }
    )


def trivy_report(*items: dict) -> str:
    return json.dumps(
        {
            "SchemaVersion": 2,
            "ArtifactName": ".",
            "ArtifactType": "filesystem",
            "Results": [
                {"Target": "Dockerfile", "Misconfigurations": items, "MisconfSummary": {"Failures": len(items)}}
            ],
        }
    )


def test_checkov_normalizes_single_and_multiple_frameworks(tmp_path: Path) -> None:
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra/main.tf").touch()
    item = {
        "check_id": "CKV_AWS_1",
        "check_name": "Enable encryption",
        "file_path": "/infra/main.tf",
        "file_line_range": [3, 7],
        "severity": "HIGH",
        "resource": "aws_bucket.demo",
    }
    report = checkov_report(item)
    [finding] = checkov(report, str(tmp_path))
    assert (finding.provider, finding.category, finding.rule_id) == ("checkov", "code-security", "checkov/CKV_AWS_1")
    assert (finding.file, finding.line, finding.severity) == ("infra/main.tf", 3, "error")
    assert checkov(json.dumps([json.loads(report), json.loads(checkov_report())]), str(tmp_path)) == [finding]


def test_trivy_normalizes_findings_and_empty_report() -> None:
    [finding] = trivy(
        trivy_report(
            {
                "ID": "DS001",
                "Message": "Use a non-root user",
                "Severity": "MEDIUM",
                "Status": "FAIL",
                "CauseMetadata": {"StartLine": 4},
                "Resolution": "Set USER",
                "PrimaryURL": "https://example.org/DS001",
            }
        ),
        "/repo",
    )
    assert (finding.provider, finding.category, finding.rule_id) == ("trivy", "code-security", "trivy/DS001")
    assert (finding.file, finding.line, finding.severity) == ("Dockerfile", 4, "warning")
    assert finding.remediation == "Set USER"
    assert trivy(trivy_report(), "/repo") == []
    assert trivy(json.dumps({"SchemaVersion": 2, "ArtifactName": ".", "ArtifactType": "filesystem"}), "/repo") == []


@pytest.mark.parametrize(
    "name,output",
    [
        ("checkov", "{}"),
        ("checkov", "[]"),
        ("checkov", "invalid"),
        ("checkov", '{"check_type":"terraform","results":{"failed_checks":[]},"summary":{"failed":1}}'),
        (
            "checkov",
            '{"check_type":"terraform","results":{"failed_checks":[]},"summary":{"failed":0,"parsing_errors":1}}',
        ),
        ("trivy", "{}"),
        ("trivy", '{"SchemaVersion":3,"ArtifactName":".","ArtifactType":"filesystem"}'),
        (
            "trivy",
            '{"SchemaVersion":2,"ArtifactName":".","ArtifactType":"filesystem","Results":[{"Target":"x","Secrets":[{}]}]}',
        ),
    ],
)
def test_malformed_or_unsupported_report_errors(repo, name: str, output: str) -> None:
    repo.tool(name, output)
    ctx = detect_repository(repo.root)
    run = run_check(ctx, Config(infrastructure_tools=[name]), only="code-security", provenance=False)
    [result] = run.results
    assert result.status == "error"
    assert run.exit_code == 2


@pytest.mark.parametrize("name,output", [("checkov", checkov_report()), ("trivy", trivy_report())])
def test_opt_in_starts_installed_binary_only_on_check(repo, monkeypatch, name: str, output: str) -> None:
    marker = repo.root / "called"
    repo.tool(name)
    script = repo.root / ".venv" / "bin" / name
    shebang = script.read_text().splitlines()[0]
    script.write_text(
        f"{shebang}\nimport os, sys, json\nfrom pathlib import Path\n"
        f"Path({str(marker)!r}).write_text(json.dumps(sys.argv[1:]))\n"
        "assert not any(k.startswith(('TRIVY_', 'CKV_', 'BC_')) for k in os.environ)\n"
        f"print({output!r})\n"
    )
    monkeypatch.setenv("TRIVY_SERVER", "https://example.org")
    monkeypatch.setenv("BC_API_KEY", "test")
    monkeypatch.setenv("CKV_FRAMEWORK", "secrets")
    ctx = detect_repository(repo.root)
    assert not plan_tasks(ctx, Config(), "code-security")[0]
    config = Config(infrastructure_tools=[name])
    run_audit(ctx, config)
    [task] = plan_tasks(ctx, config, "code-security", preview=True)[0]
    assert task.id == name
    assert not marker.exists()
    run = run_check(ctx, config, only="code-security", provenance=False)
    assert run.exit_code == 0
    args = json.loads(marker.read_text())
    if name == "checkov":
        assert "--skip-download" in args and "--skip-results-upload" in args
        assert args[args.index("--download-external-modules") + 1] == "false"
        assert args[args.index("--framework") + 1] == "terraform"
    else:
        assert args[args.index("--scanners") + 1] == "misconfig"
        assert "terraform" not in args[args.index("--misconfig-scanners") + 1]
        assert all(flag in args for flag in ("--offline-scan", "--skip-check-update", "--disable-telemetry"))
    assert not Path(args[1]).exists()  # Temporary scanner configuration is removed.


def test_configured_missing_scanner_is_an_error(repo) -> None:
    ctx = detect_repository(repo.root)
    config = Config(infrastructure_tools=["trivy"])
    [task] = plan_tasks(ctx, config, "code-security", preview=True)[0]
    assert task.unavailable and task.command is None
    run = run_check(ctx, config, only="code-security", provenance=False)
    assert run.exit_code == 2 and run.results[0].status == "error"


@pytest.mark.parametrize("name,output", [("checkov", checkov_report()), ("trivy", trivy_report())])
def test_failure_exit_without_findings_errors(repo, name: str, output: str) -> None:
    repo.tool(name, output, exit_code=1)
    run = run_check(
        detect_repository(repo.root), Config(infrastructure_tools=[name]), "code-security", provenance=False
    )
    assert run.exit_code == 2


def test_unmatched_absolute_checkov_path_is_not_attributed(tmp_path: Path) -> None:
    item = {"check_id": "CKV_AWS_1", "check_name": "Enable encryption", "file_path": "/external/main.tf"}
    [finding] = checkov(checkov_report(item), str(tmp_path))
    assert finding.file is None
    item["file_path"] = "../external/main.tf"
    [finding] = checkov(checkov_report(item), str(tmp_path))
    assert finding.file is None


def test_scanner_findings_flow_through_check(repo) -> None:
    repo.write("infra/main.tf", 'resource "aws_s3_bucket" "demo" {}')
    repo.tool(
        "checkov",
        checkov_report(
            {
                "check_id": "CKV_AWS_1",
                "check_name": "Encrypt bucket",
                "file_path": "/infra/main.tf",
                "file_line_range": [1, 2],
            }
        ),
        exit_code=1,
    )
    repo.tool("trivy", trivy_report({"ID": "DS001", "Message": "Use a non-root user", "Severity": "LOW"}), exit_code=1)
    config = Config(infrastructure_tools=["checkov", "trivy"])
    run = run_check(detect_repository(repo.root), config, "code-security", provenance=False)
    assert run.exit_code == 1
    assert {r.provider: r.status for r in run.results} == {"checkov": "fail", "trivy": "warn"}
    assert next(r for r in run.results if r.provider == "checkov").findings[0].file == "infra/main.tf"
