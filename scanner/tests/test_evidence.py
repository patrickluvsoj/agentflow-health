"""Battery: evidence readers (run records, sessions, cron output) + cache (E8)."""
import json

from agentflow_health.evidence.cache import EvidenceCache
from agentflow_health.evidence.cron_output_reader import parse_cron_output, read_cron_output_runs
from agentflow_health.evidence.run_record_reader import parse_run_record, read_run_records
from agentflow_health.evidence.session_reader import (
    REDACTED, chat_session_files, cron_id_from_filename, parse_session, read_session_runs,
)
from agentflow_health.redaction import REDACTED as R2


def test_cron_output_failed_run(fixture_profile):
    path = fixture_profile / "cron" / "output" / "analysis001" / "2026-07-03_09-14-22.md"
    run = parse_cron_output(path)
    assert run["status"] == "error"
    assert run["started_at"] == "2026-07-03T09:14:22"
    assert "TimeoutError" in run["error"]["message"]
    assert run["evidence"]["source"] == "cron_output"
    assert run["evidence"]["legacy"] is True


def test_cron_output_ok_run(fixture_profile):
    path = fixture_profile / "cron" / "output" / "analysis001" / "2026-06-26_08-09-35.md"
    run = parse_cron_output(path)
    assert run["status"] == "ok"
    assert run["error"] is None


def test_cron_output_missing_dir_returns_empty(fixture_profile, cache):
    assert read_cron_output_runs(fixture_profile / "cron" / "output", "nope999", cache) == []


def test_session_trace_steps_and_error_location(fixture_sessions):
    path = fixture_sessions / "session_cron_agentic01_20260701_120000.json"
    run = parse_session(path)
    assert run["status"] == "error"
    trace = run["trace"]
    assert len(trace["steps"]) == 2
    assert trace["failing_step_index"] == 1
    assert trace["steps"][1]["name"] == "web_extract"
    assert trace["steps"][1]["status"] == "error"
    assert run["error"]["failing_step_index"] == 1
    assert trace["model"] == "gpt-5.5"


def test_session_redaction_preserves_structure(fixture_sessions):
    run = parse_session(fixture_sessions / "session_cron_agentic01_20260701_120000.json")
    step0 = run["trace"]["steps"][0]
    # step 0's tool result contains a Bearer token -> content redacted, structure kept
    assert step0["redacted"] is True
    assert step0["detail"] == R2
    assert step0["name"] == "fetch_sources"
    assert step0["index"] == 0


def test_session_oversized_degrades(tmp_path):
    big = tmp_path / "session_cron_x_1.json"
    big.write_bytes(b"x" * (6 * 1024 * 1024))
    run = parse_session(big)
    assert run["status"] == "unknown"
    assert "too large" in run["error"]["message"]


def test_session_unreadable_json(tmp_path):
    bad = tmp_path / "session_cron_y_1.json"
    bad.write_text("{broken")
    run = parse_session(bad)
    assert run["status"] == "unknown"
    assert "unreadable" in run["error"]["message"]


def test_cron_id_from_filename(fixture_sessions):
    path = fixture_sessions / "session_cron_agentic01_20260701_120000.json"
    assert cron_id_from_filename(path) == "agentic01"


def test_chat_session_files_excludes_cron(fixture_sessions):
    files = chat_session_files(fixture_sessions)
    names = [f.name for f in files]
    assert len(files) == 2
    assert all(not n.startswith("session_cron_") for n in names)


def test_run_record_valid(fixture_profile):
    rec = fixture_profile / "run-records" / "scout001" / "2026-07-05-run.json"
    run = parse_run_record(rec)
    assert run["_invalid"] is None
    assert run["status"] == "ok"
    assert run["evidence"]["source"] == "run_record"
    assert run["evidence"]["legacy"] is False
    assert len(run["trace"]["steps"]) == 3
    assert run["io"]["outputs"][0]["path"] == "/Users/testuser/vault/watchlist.json"


def test_run_record_future_schema_version_non_conforming(fixture_profile):
    rec = fixture_profile / "run-records" / "scout001" / "bad-version.json"
    run = parse_run_record(rec)
    assert run["_invalid"] is not None
    assert "unsupported" in run["_invalid"]


def test_read_run_records_splits_valid_invalid(fixture_profile, cache):
    runs, invalid = read_run_records(fixture_profile / "run-records", "scout001", cache)
    assert len(runs) == 1
    assert len(invalid) == 1


def test_evidence_cache_reuses(tmp_path, fixture_profile):
    cache = EvidenceCache(tmp_path / "c")
    path = fixture_profile / "cron" / "output" / "analysis001" / "2026-07-03_09-14-22.md"
    first = cache.get_or_derive(path, parse_cron_output)
    second = cache.get_or_derive(path, parse_cron_output)
    assert first == second
    assert cache.derived == 1
    assert cache.reused == 1


def test_evidence_cache_invalidates_on_change(tmp_path):
    cache = EvidenceCache(tmp_path / "c")
    f = tmp_path / "analysis001"
    f.mkdir()
    md = f / "run.md"
    md.write_text("# Cron Job: X\n**Run Time:** 2026-07-01 00:00:00\n")
    cache.get_or_derive(md, parse_cron_output)
    md.write_text("# Cron Job: X (FAILED)\n**Run Time:** 2026-07-01 00:00:00\nERROR: boom\n")
    run = cache.get_or_derive(md, parse_cron_output)
    assert run["status"] == "error"
    assert cache.derived == 2
