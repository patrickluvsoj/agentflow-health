import json

from agentflow_health.cli import main
from agentflow_health.config import REPO_ROOT, ScanConfig
from agentflow_health.report import render_report
from agentflow_health.serve import serve


def _seed_dashboard_build(tmp_path, monkeypatch):
    repo_root = tmp_path / "repo"
    dist_index = repo_root / "dashboard" / "dist" / "index.html"
    dist_index.parent.mkdir(parents=True)
    dist_index.write_text("<!doctype html>")
    monkeypatch.setattr("agentflow_health.cli.REPO_ROOT", repo_root)


def _definition(**overrides):
    base = {
        "workflow_id": "cli-valid",
        "name": "CLI Valid",
        "summary": None,
        "status": "confirmed",
        "source_system": "manual",
        "process_ids": [],
        "data_nodes": [],
        "edges": [],
    }
    base.update(overrides)
    return base


def test_validate_definition_cli_json_success_and_failure(tmp_path, fixture_profile, fixture_sessions, capsys):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_definition(process_ids=["scout001"])))
    assert main([
        "--profile", str(fixture_profile), "validate-definition", str(good),
        "--sessions-dir", str(fixture_sessions), "--out", str(tmp_path / "out"), "--json",
    ]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["contract_version"] == 1
    assert out["command"] == "validate-definition"
    assert out["mode"] == "json"
    assert out["status"] == "ready"
    assert out["profile_path"] == str(fixture_profile)
    assert out["output"]["store"] == str(tmp_path / "out")
    assert out["ok"] is True
    assert out["diagnostics"] == []

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_definition(extra="nope")))
    assert main(["validate-definition", str(bad), "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert out["diagnostics"][0]["code"] == "AFH-DEF-001"
    assert out["diagnostics"][0]["severity"] == "error"
    assert out["diagnostics"][0]["json_pointer"] == out["diagnostics"][0]["pointer"]
    assert out["diagnostics"][0]["next_action"]


def test_scan_json_prints_envelope_with_exact_next_command(tmp_path, fixture_profile, fixture_sessions, capsys):
    out_dir = tmp_path / "store"
    rc = main([
        "scan", "--json", "--profile", str(fixture_profile),
        "--sessions-dir", str(fixture_sessions), "--out", str(out_dir),
    ])
    assert rc == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["contract_version"] == 1
    assert envelope["command"] == "scan"
    assert envelope["status"] == "ready"
    assert envelope["ok"] is True
    assert envelope["store"] == str(out_dir)
    assert envelope["output"]["store"] == str(out_dir)
    assert envelope["summary"]["workflows"] == envelope["workflow_count"]
    assert "errors" in envelope["summary"]
    assert "warnings" in envelope["summary"]
    assert "invalid_definitions" in envelope["summary"]
    assert "unlinked_evidence" in envelope["summary"]
    assert envelope["next_command"] == f"agentflow-health serve --out {out_dir}"
    assert envelope["index_path"] == str(out_dir / "manifests" / "index.json")


def test_doctor_json_reports_missing_store_as_warning_next_scan(
    tmp_path, fixture_profile, fixture_sessions, capsys, monkeypatch
):
    _seed_dashboard_build(tmp_path, monkeypatch)
    out_dir = tmp_path / "missing-store"
    rc = main([
        "doctor", "--json", "--profile", str(fixture_profile),
        "--sessions-dir", str(fixture_sessions), "--out", str(out_dir),
    ])
    assert rc == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["contract_version"] == 1
    assert envelope["command"] == "doctor"
    assert envelope["ok"] is True
    assert envelope["status"] == "ready"
    assert envelope["diagnostics"][0]["code"] == "AFH-STORE-001"
    assert envelope["diagnostics"][0]["severity"] == "warning"
    assert envelope["next_command"] == f"agentflow-health scan --profile {fixture_profile} --sessions-dir {fixture_sessions} --out {out_dir}"
    assert envelope["summary"]["warnings"] >= 1


def test_serve_and_report_missing_store_name_resolved_out_and_suggestion(tmp_path):
    cfg = ScanConfig(out_dir=tmp_path / "requested-store")

    for fn in (lambda: render_report(cfg), lambda: serve(cfg, port=0)):
        try:
            fn()
        except SystemExit as exc:
            msg = str(exc)
        else:  # pragma: no cover - serve would block if preflight regresses
            raise AssertionError("missing store preflight did not stop")
        assert str((tmp_path / "requested-store").resolve()) in msg
        assert "agentflow-health scan" in msg
        assert "likely" in msg.lower()


def test_generated_type_script_includes_workflow_definition_schema():
    text = (REPO_ROOT / "dashboard" / "scripts" / "gen-types.mjs").read_text()
    assert "workflow-definition.schema.json" in text
    assert "workflow-definition.ts" in text


def test_version_json_includes_contract_versions(capsys):
    assert main(["--version", "--json"]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["package_version"]
    assert envelope["definition_schema_version"]
    assert envelope["manifest_schema_version"]
    assert envelope["run_record_schema_version"]


def test_help_exits_successfully_and_invalid_usage_still_returns_two(capsys):
    assert main(["--help"]) == 0
    assert "Hermes Agentic Workflow Debugger" in capsys.readouterr().out

    assert main(["definitely-not-a-command"]) == 2
    assert "invalid choice" in capsys.readouterr().err


def test_global_json_flag_before_subcommand_is_not_clobbered(
    tmp_path, fixture_profile, fixture_sessions, capsys, monkeypatch
):
    _seed_dashboard_build(tmp_path, monkeypatch)
    assert main([
        "--json", "--profile", str(fixture_profile),
        "--sessions-dir", str(fixture_sessions), "--out", str(tmp_path / "store"),
        "doctor",
    ]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["command"] == "doctor"
    assert envelope["mode"] == "json"


def test_report_partially_created_store_uses_actionable_preflight(tmp_path):
    cfg = ScanConfig(out_dir=tmp_path / "partial")
    cfg.manifests_dir.mkdir(parents=True)
    try:
        render_report(cfg)
    except SystemExit as exc:
        message = str(exc)
    else:
        raise AssertionError("partially-created store did not fail preflight")
    assert "agentflow-health scan" in message
    assert str(cfg.out_dir.resolve()) in message
