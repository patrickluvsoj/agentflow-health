"""Battery: full scan on the fixture profile -> validated manifests, proposals, report."""
import json
import shutil
from pathlib import Path

import pytest

from agentflow_health.config import ScanConfig
from agentflow_health.report import render_report
from agentflow_health.scan import definition_coverage_gap_findings, run_scan

XSS_NAME = "Industry <script>alert(1)</script> Pipeline"


def _confirmed_definition(artifact_dir: Path) -> dict:
    watchlist = artifact_dir / "watchlist.json"
    watchlist.write_text("{}")  # exists
    note = artifact_dir / "note.md"  # missing on purpose
    return {
        "workflow_id": "industry-test",
        "name": XSS_NAME,
        "summary": "Test pipeline",
        "status": "confirmed",
        "source_system": "hermes_cron",
        "anchor_process_id": None,
        "primary_skill": None,
        "process_ids": ["scout001", "analysis001", "gate001"],
        "data_nodes": [
            {"node_id": "data-watchlist", "label": "watchlist.json", "kind": "json_state",
             "path": str(watchlist), "state": "unknown", "redacted": False},
            {"node_id": "data-note", "label": "note.md", "kind": "document",
             "path": str(note), "state": "unknown", "redacted": False},
        ],
        "edges": [
            {"from": "scout001", "to": "data-watchlist"},
            {"from": "data-watchlist", "to": "analysis001"},
            {"from": "analysis001", "to": "data-note"},
            {"from": "data-note", "to": "gate001"},
        ],
    }


def _applier_definition() -> dict:
    return {
        "workflow_id": "wf-applier",
        "name": "Job Application Submitter",
        "summary": "Chat-triggered applier",
        "status": "confirmed",
        "source_system": "hermes_chat",
        "primary_skill": "job-applier-skill",
        "process_ids": [],
        "data_nodes": [],
        "edges": [],
        "detached_sessions": [],
    }


@pytest.fixture
def scanned(tmp_path, fixture_profile, fixture_sessions):
    out = tmp_path / ".agentflow-health"
    cfg = ScanConfig(profile=fixture_profile, sessions_dir=fixture_sessions, out_dir=out)
    cfg.workflows_dir.mkdir(parents=True)
    (cfg.workflows_dir / "industry-test.json").write_text(json.dumps(_confirmed_definition(tmp_path)))
    (cfg.workflows_dir / "wf-applier.json").write_text(json.dumps(_applier_definition()))
    index = run_scan(cfg)
    return cfg, index


def _manifest(cfg, wid):
    return json.loads((cfg.manifests_dir / f"{wid}.json").read_text())


def test_scan_produces_validated_manifests(scanned):
    cfg, index = scanned
    wids = {w["workflow_id"] for w in index["workflows"]}
    assert "industry-test" in wids
    assert "wf-applier" in wids
    assert "single-agentic01" in wids  # ungrouped process stays visible


def test_industry_manifest_error_rollup_and_evidence(scanned):
    cfg, _ = scanned
    m = _manifest(cfg, "industry-test")
    assert m["status"] == "error"  # analysis001 failed -> rollup error (2A)
    analysis = next(p for p in m["processes"] if p["process_id"] == "analysis001")
    # no_agent cron: run history from cron output records, not sessions
    assert len(analysis["runs"]) >= 2
    sources = {r["evidence"]["source"] for r in analysis["runs"]}
    assert "cron_output" in sources
    latest = analysis["runs"][0]
    assert latest["status"] == "error"
    assert "TimeoutError" in latest["error"]["message"]
    assert "916s" in latest["error"]["message"]  # exact real error string


def test_scout_conforming_run_record(scanned):
    cfg, _ = scanned
    m = _manifest(cfg, "industry-test")
    scout = next(p for p in m["processes"] if p["process_id"] == "scout001")
    assert scout["conforming"] is True
    record_runs = [r for r in scout["runs"] if r["evidence"]["source"] == "run_record"]
    assert record_runs and record_runs[0]["trace"]["steps"]
    # invalid record surfaced as non_conforming finding
    assert any(f["type"] == "non_conforming_process" and f["process_id"] == "scout001"
               for f in m["health_findings"])


def test_workflow_runs_anchor_and_links(scanned):
    cfg, _ = scanned
    m = _manifest(cfg, "industry-test")
    assert m["anchor_process_id"] == "analysis001"  # gate never ran -> latest-in-chain
    wr = m["workflow_runs"][0]
    scout_link = next(l for l in wr["links"] if l["process_id"] == "scout001")
    assert scout_link["link"] in ("linked", "assumed")
    assert wr["status"] in ("error", "broken")


def test_missing_artifact_finding_and_never_run(scanned):
    cfg, _ = scanned
    m = _manifest(cfg, "industry-test")
    assert any(f["type"] == "missing_artifact" and "note.md" in (f.get("path") or "")
               for f in m["health_findings"])
    gate = next(p for p in m["processes"] if p["process_id"] == "gate001")
    assert gate["status"] == "never_run"
    assert any(f["type"] == "never_run" and f["process_id"] == "gate001" for f in m["health_findings"])
    node_states = {n["node_id"]: n["state"] for n in m["data_nodes"]}
    assert node_states["data-watchlist"] == "exists"
    assert node_states["data-note"] == "missing"


def test_versions_semver_label_from_frontmatter(scanned):
    cfg, _ = scanned
    m = _manifest(cfg, "industry-test")
    analysis = next(p for p in m["processes"] if p["process_id"] == "analysis001")
    assert analysis["current_version"] == "1.2.0"
    assert analysis["versions"][0]["version"] == "v1"


def test_chat_attribution_in_applier_manifest(scanned):
    cfg, index = scanned
    m = _manifest(cfg, "wf-applier")
    chat_proc = next(p for p in m["processes"] if p["type"] == "skill")
    assert len(chat_proc["runs"]) == 1
    assert index["attribution"]["attributed"] == 1
    assert index["attribution"]["unattributed"] == 1


def test_agentic_session_trace_in_single_workflow(scanned):
    cfg, _ = scanned
    m = _manifest(cfg, "single-agentic01")
    proc = m["processes"][0]
    session_runs = [r for r in proc["runs"] if r["evidence"]["source"] == "session"]
    assert session_runs
    trace = session_runs[0]["trace"]
    assert trace["failing_step_index"] == 1
    assert trace["steps"][0]["redacted"] is True  # secret redacted, structure preserved


def test_proposer_wrote_proposal_for_shared_paths(scanned):
    cfg, _ = scanned
    # scout/analysis/gate already covered by the confirmed definition -> no duplicate proposal
    proposals = [json.loads(f.read_text()) for f in cfg.workflows_dir.glob("proposed-*.json")]
    for p in proposals:
        assert not set(p["process_ids"]) <= {"scout001", "analysis001", "gate001"}


def test_partial_scan_missing_jobs_visible(tmp_path, fixture_sessions):
    empty_profile = tmp_path / "empty-profile"
    (empty_profile / "cron").mkdir(parents=True)
    cfg = ScanConfig(profile=empty_profile, sessions_dir=fixture_sessions, out_dir=tmp_path / "out")
    index = run_scan(cfg)
    assert index["partial"] is True
    assert index["workflows"] == []


def test_report_escapes_html_and_redacts(scanned):
    cfg, _ = scanned
    out = render_report(cfg)
    html_text = out.read_text()
    assert "<script>alert(1)</script>" not in html_text  # escaped
    assert "&lt;script&gt;" in html_text
    assert "abcdef1234567890xyz" not in html_text  # session secret never reaches export
    assert "TimeoutError" in html_text  # real error visible
    assert "no known-good baseline yet" in html_text


def test_rescan_reuses_evidence_cache(scanned):
    cfg, first = scanned
    index2 = run_scan(cfg)
    assert index2["evidence_reused"] > 0


def test_index_orders_status_then_recency_then_casefolded_name(scanned):
    cfg, index = scanned
    rank = {"error": 0, "warning": 1, "unknown": 2, "ok": 3}
    workflows = index["workflows"]
    assert [rank[w["status"]] for w in workflows] == sorted(rank[w["status"]] for w in workflows)
    for status in {w["status"] for w in workflows}:
        group = [w for w in workflows if w["status"] == status]
        for left, right in zip(group, group[1:]):
            lkey = (left.get("last_run_at") or "", left["name"].casefold(), left["workflow_id"].casefold())
            rkey = (right.get("last_run_at") or "", right["name"].casefold(), right["workflow_id"].casefold())
            assert lkey[0] > rkey[0] or (lkey[0] == rkey[0] and lkey[1:] <= rkey[1:])


def test_index_last_run_at_is_max_valid_process_run_start(scanned):
    cfg, index = scanned
    for entry in index["workflows"]:
        m = _manifest(cfg, entry["workflow_id"])
        starts = [r.get("started_at") for p in m["processes"] for r in p["runs"] if r.get("started_at")]
        if starts:
            assert entry["last_run_at"] == max(starts)


def test_confirmed_definition_gets_coverage_gap_for_overlapping_high_confidence_proposal(tmp_path, fixture_profile, fixture_sessions):
    out = tmp_path / ".agentflow-health"
    cfg = ScanConfig(profile=fixture_profile, sessions_dir=fixture_sessions, out_dir=out)
    cfg.workflows_dir.mkdir(parents=True)
    partial = _confirmed_definition(tmp_path)
    partial["workflow_id"] = "partial-industry"
    partial["process_ids"] = ["scout001", "analysis001"]
    partial["edges"] = partial["edges"][:2]
    (cfg.workflows_dir / "partial-industry.json").write_text(json.dumps(partial))
    run_scan(cfg)
    m = _manifest(cfg, "partial-industry")
    finding = next(f for f in m["health_findings"] if f["type"] == "definition_coverage_gap")
    assert finding["severity"] == "warning"
    assert "gate001" in finding["message"]


def test_broad_low_overlap_proposal_does_not_create_false_coverage_gap():
    definition = {
        "workflow_id": "focused",
        "status": "confirmed",
        "process_ids": ["source", "apply", "evaluate"],
    }
    broad_cluster = {
        "process_ids": ["source", "evaluate", *[f"unrelated-{i}" for i in range(8)]],
    }

    assert definition_coverage_gap_findings(definition, [broad_cluster]) == []
