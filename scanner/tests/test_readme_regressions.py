"""Regressions from the pre-publish README audit: CLI flag ordering, silent
definition skips, proposal overwrites, cross-source run dedupe, error redaction."""
import json

import pytest

from agentflow_health.cli import main
from agentflow_health.evidence.cron_output_reader import parse_cron_output
from agentflow_health.evidence.run_record_reader import parse_run_record
from agentflow_health.proposer import load_definitions, write_proposals
from agentflow_health.scan import _dedupe_runs


def test_cli_global_flags_after_subcommand(tmp_path, fixture_profile, fixture_sessions):
    """README/Makefile/dashboard all use `scan --profile X` — both orders must work."""
    rc = main(["scan", "--profile", str(fixture_profile),
               "--sessions-dir", str(fixture_sessions), "--out", str(tmp_path / "a")])
    assert rc == 0
    assert (tmp_path / "a" / "manifests" / "index.json").exists()


def test_cli_global_flags_before_subcommand(tmp_path, fixture_profile, fixture_sessions):
    rc = main(["--profile", str(fixture_profile), "--sessions-dir", str(fixture_sessions),
               "--out", str(tmp_path / "b"), "scan"])
    assert rc == 0
    assert (tmp_path / "b" / "manifests" / "index.json").exists()


def test_cli_post_subcommand_flag_overrides_pre(tmp_path, fixture_profile, fixture_sessions):
    """The later (post-subcommand) occurrence wins; the subparser default must not clobber."""
    rc = main(["--out", str(tmp_path / "ignored"), "scan", "--out", str(tmp_path / "wins"),
               "--profile", str(fixture_profile), "--sessions-dir", str(fixture_sessions)])
    assert rc == 0
    assert (tmp_path / "wins" / "manifests" / "index.json").exists()
    assert not (tmp_path / "ignored").exists()


def test_definition_with_comments_warns_not_silent(tmp_path, capsys):
    wf = tmp_path / "workflows"
    wf.mkdir()
    (wf / "broken.json").write_text('{\n  "workflow_id": "x",  // comment\n}\n')
    defs = load_definitions(wf)
    assert defs == []
    err = capsys.readouterr().err
    assert "broken.json" in err
    assert "not strict JSON" in err


def test_proposals_never_overwrite_existing_file(tmp_path):
    wf = tmp_path / "workflows"
    wf.mkdir()
    confirmed = {"workflow_id": "proposed-my-pipeline", "status": "confirmed", "process_ids": ["a", "b", "d"]}
    (wf / "proposed-my-pipeline.json").write_text(json.dumps(confirmed))
    # a new proposal with the same filename but different membership must not clobber it
    prop = {"workflow_id": "proposed-my-pipeline", "status": "proposed",
            "process_ids": ["a", "b", "c"], "data_nodes": [], "edges": []}
    written = write_proposals(wf, [prop])
    assert written == 0
    assert json.loads((wf / "proposed-my-pipeline.json").read_text())["status"] == "confirmed"


def _run(rid, started, source, status="ok"):
    return {"run_id": rid, "process_id": "p", "started_at": started, "ended_at": None,
            "status": status, "error": None,
            "evidence": {"source": source, "path": None, "legacy": True},
            "trace": None, "io": {"inputs": [], "outputs": []}}


def test_dedupe_same_instant_keeps_richest_source():
    session = _run("s1", "2026-05-22T08:02:33", "session")
    cronout = _run("c1", "2026-05-22T08:02:20", "cron_output")  # same minute is NOT same -> both kept
    same_minute_cronout = _run("c2", "2026-05-22T08:02:59", "cron_output")
    merged = _dedupe_runs([session, same_minute_cronout], None)
    assert len(merged) == 1
    assert merged[0]["evidence"]["source"] == "session"  # richer wins
    merged2 = _dedupe_runs([session, cronout], None)
    assert len(merged2) == 1  # same minute bucket


def test_dedupe_distinct_runs_all_kept():
    runs = [_run("a", "2026-07-03T09:14:22", "cron_output"),
            _run("b", "2026-06-26T08:09:35", "cron_output")]
    state = _run("s", "2026-07-03T09:14:00", "cron_state")  # same minute as a -> dropped
    merged = _dedupe_runs(runs, state)
    assert [r["run_id"] for r in merged] == ["a", "b"]


def test_cron_output_error_is_redacted(tmp_path):
    d = tmp_path / "proc1"
    d.mkdir()
    md = d / "run.md"
    md.write_text("# Cron Job: X (FAILED)\n**Run Time:** 2026-07-01 00:00:00\n"
                  "ERROR: auth failed with Bearer abcdef1234567890xyz\n")
    run = parse_cron_output(md)
    assert run["status"] == "error"
    assert "abcdef1234567890xyz" not in run["error"]["message"]


def test_run_record_detail_and_error_redacted(tmp_path):
    d = tmp_path / "proc1"
    d.mkdir()
    rec = d / "r.json"
    rec.write_text(json.dumps({
        "schema_version": "0.1", "run_id": "r1", "process_id": "proc1",
        "started_at": "2026-07-01T00:00:00", "status": "error",
        "steps": [{"name": "call_api", "status": "error", "detail": "used sk-live1234567890abcd token"}],
        "error": {"message": "failed with Bearer abcdef1234567890xyz"},
    }))
    run = parse_run_record(rec)
    assert "sk-live1234567890abcd" not in json.dumps(run)
    assert "abcdef1234567890xyz" not in json.dumps(run)
    assert run["trace"]["steps"][0]["redacted"] is True
