"""Battery: lineage linker (E2), version store (D10/D13), snapshots + what-changed."""
from pathlib import Path

from agentflow_health.lineage_linker import build_workflow_runs, pick_anchor
from agentflow_health.snapshot_store import SnapshotStore, workflow_snapshot_entry
from agentflow_health.version_store import VersionStore


def _proc(pid, runs=None, status="ok"):
    return {"process_id": pid, "type": "cron", "name": pid, "status": status,
            "definition_refs": [], "referenced_skills": [], "runtime": {},
            "versions": [], "runs": runs or [], "conforming": False}


def _run(rid, pid, started, status="ok", source="cron_output", outputs=None):
    return {"run_id": rid, "process_id": pid, "started_at": started, "ended_at": None,
            "status": status, "error": None,
            "evidence": {"source": source, "path": None, "legacy": source != "run_record"},
            "trace": None,
            "io": {"inputs": [], "outputs": [{"path": p, "exists": None, "redacted": False} for p in outputs or []]}}


EDGES = [
    {"from": "scout", "to": "data-w"}, {"from": "data-w", "to": "analysis"},
    {"from": "analysis", "to": "data-n"}, {"from": "data-n", "to": "gate"},
]
NODES = [
    {"node_id": "data-w", "label": "watchlist", "kind": "file", "path": "/v/watchlist.json", "state": "exists", "redacted": False},
    {"node_id": "data-n", "label": "note", "kind": "file", "path": "/v/note.md", "state": "missing", "redacted": False},
]


def test_anchor_terminal_never_ran_falls_back_to_latest_in_chain():
    procs = [
        _proc("scout", [_run("s1", "scout", "2026-06-29T20:00:00")]),
        _proc("analysis", [_run("a1", "analysis", "2026-07-03T08:00:00", "error")], "error"),
        _proc("gate", [], "never_run"),
    ]
    anchor = pick_anchor(procs, EDGES, None)
    assert anchor == "analysis"


def test_workflow_run_links_upstream_assumed_and_broken_status():
    procs = [
        _proc("scout", [_run("s1", "scout", "2026-06-29T20:00:00", "error")], "error"),
        _proc("analysis", [_run("a1", "analysis", "2026-07-03T08:00:00", "ok")]),
        _proc("gate", [], "never_run"),
    ]
    runs, anchor = build_workflow_runs("wf", procs, EDGES, NODES, None)
    assert anchor == "analysis"
    wr = runs[0]
    link = next(l for l in wr["links"] if l["process_id"] == "scout")
    assert link["link"] == "assumed"  # no conforming record -> time-order only
    assert wr["status"] == "broken"   # upstream failed


def test_workflow_run_declared_lineage_is_linked():
    procs = [
        _proc("scout", [_run("s1", "scout", "2026-06-29T20:00:00", "ok", "run_record", ["/v/watchlist.json"])]),
        _proc("analysis", [_run("a1", "analysis", "2026-07-03T08:00:00", "error")], "error"),
        _proc("gate", [], "never_run"),
    ]
    runs, _ = build_workflow_runs("wf", procs, EDGES, NODES, None)
    link = next(l for l in runs[0]["links"] if l["process_id"] == "scout")
    assert link["link"] == "linked"


def test_ambiguous_two_upstream_runs_attaches_most_recent_prior():
    procs = [
        _proc("scout", [
            _run("s1", "scout", "2026-06-22T20:00:00"),
            _run("s2", "scout", "2026-06-29T20:00:00"),
        ]),
        _proc("analysis", [_run("a1", "analysis", "2026-07-03T08:00:00")]),
        _proc("gate", [], "never_run"),
    ]
    runs, _ = build_workflow_runs("wf", procs, EDGES, NODES, None)
    link = next(l for l in runs[0]["links"] if l["process_id"] == "scout")
    assert link["run_id"] == "s2"
    assert link["link"] == "assumed"  # never asserted as fact


def test_one_upstream_feeds_multiple_workflow_runs():
    procs = [
        _proc("scout", [_run("s1", "scout", "2026-06-29T20:00:00")]),
        _proc("analysis", [
            _run("a1", "analysis", "2026-06-30T08:00:00"),
            _run("a2", "analysis", "2026-07-02T08:00:00"),
            _run("a3", "analysis", "2026-07-04T08:00:00"),
        ]),
        _proc("gate", [], "never_run"),
    ]
    runs, _ = build_workflow_runs("wf", procs, EDGES, NODES, None)
    assert len(runs) == 3
    for wr in runs:
        link = next(l for l in wr["links"] if l["process_id"] == "scout")
        assert link["run_id"] == "s1"  # shown as-is, not deduplicated (E2)


def test_version_store_first_scan_v1_no_diff(tmp_path):
    skill = tmp_path / "SKILL.md"
    skill.write_text("---\nversion: 1.0.0\n---\nhello")
    store = VersionStore(tmp_path / "versions")
    refs = [{"kind": "skill", "path": str(skill), "exists": True, "hash": "abc", "version_label": "1.0.0"}]
    records = store.observe("p1", refs, "1.0.0")
    assert len(records) == 1
    assert records[0]["version"] == "v1"
    assert records[0]["diff"] is None
    assert records[0]["semver_label"] == "1.0.0"


def test_version_store_change_creates_v2_with_redacted_diff(tmp_path):
    skill = tmp_path / "SKILL.md"
    skill.write_text("---\nversion: 1.0.0\n---\nstep one")
    store = VersionStore(tmp_path / "versions")
    refs = [{"kind": "skill", "path": str(skill), "exists": True, "hash": "h1", "version_label": "1.0.0"}]
    store.observe("p1", refs, "1.0.0")
    skill.write_text("---\nversion: 1.1.0\n---\nstep one\nuse key Bearer abcdef1234567890xyz")
    refs2 = [{"kind": "skill", "path": str(skill), "exists": True, "hash": "h2", "version_label": "1.1.0"}]
    records = store.observe("p1", refs2, "1.1.0")
    assert len(records) == 2
    v2 = records[1]
    assert v2["version"] == "v2"
    assert v2["diff"] is not None
    assert "abcdef1234567890xyz" not in v2["diff"]  # redact-in-store
    assert v2["diff_stat"] is not None


def test_version_store_unchanged_no_new_record(tmp_path):
    skill = tmp_path / "SKILL.md"
    skill.write_text("same")
    store = VersionStore(tmp_path / "versions")
    refs = [{"kind": "skill", "path": str(skill), "exists": True, "hash": "h1", "version_label": None}]
    store.observe("p1", refs, None)
    records = store.observe("p1", refs, None)
    assert len(records) == 1


def test_snapshot_lkg_and_what_changed(tmp_path):
    store = SnapshotStore(tmp_path / "snaps")
    manifest_ok = {
        "status": "ok",
        "processes": [{"definition_refs": [{"path": "/s.py", "hash": "aaa"}]}],
        "data_nodes": [{"node_id": "d1", "state": "exists", "mtime": "t1", "path": "/v/x"}],
        "health_findings": [],
    }
    store.write({"wf1": workflow_snapshot_entry(manifest_ok)}, "0.1.0", False)
    lkg = store.last_known_good("wf1")
    assert lkg is not None

    manifest_bad = {
        "status": "error",
        "processes": [{"definition_refs": [{"path": "/s.py", "hash": "bbb"}]}],
        "data_nodes": [{"node_id": "d1", "state": "missing", "mtime": None, "path": "/v/x"}],
        "health_findings": [],
    }
    wc = SnapshotStore.what_changed(workflow_snapshot_entry(manifest_bad), lkg)
    assert wc["change_count"] == 2
    assert wc["definition_changes"][0]["change"] == "modified"
    assert wc["artifact_changes"][0]["to"] == "missing"


def test_no_baseline_yet_returns_none(tmp_path):
    store = SnapshotStore(tmp_path / "snaps")
    assert store.last_known_good("nope") is None
    assert SnapshotStore.what_changed({}, None) is None
