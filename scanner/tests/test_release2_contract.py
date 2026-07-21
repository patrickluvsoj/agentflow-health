import json
import shutil
from pathlib import Path

import jsonschema

from agentflow_health import DEFINITION_SCHEMA_VERSION, RUN_RECORD_SCHEMA_VERSION, SCHEMA_VERSION
from agentflow_health.config import ScanConfig, load_schema
from agentflow_health.definition_loader import validate_definition_file
from agentflow_health.evidence.run_record_reader import parse_run_record
from agentflow_health.lineage_linker import build_workflow_runs
from agentflow_health.scan import run_scan
from agentflow_health.script_scanner import resolve_script_ref

HASH = "a" * 64


def _base_definition(**overrides):
    definition = {
        "workflow_id": "r2-workflow",
        "name": "R2 Workflow",
        "status": "confirmed",
        "source_system": "manual",
        "process_ids": [],
        "declared_processes": [],
        "anchor_process_id": None,
        "data_nodes": [],
        "edges": [],
    }
    definition.update(overrides)
    return definition


def _stage(process_id="stage:producer", role="producer", **overrides):
    stage = {
        "process_id": process_id,
        "type": "stage",
        "name": "Declared producer",
        "role": role,
        "definition_refs": [],
        "referenced_skills": [],
        "enabled": True,
        "gating": None,
        "evidence_contract": {"source": "run_record"},
    }
    stage.update(overrides)
    return stage


def _run_record_v02(run_id="declared-run", process_id="stage:producer", **overrides):
    record = {
        "schema_version": "0.2",
        "run_id": run_id,
        "process_id": process_id,
        "started_at": "2026-07-05T20:01:17Z",
        "ended_at": "2026-07-05T20:02:00Z",
        "status": "ok",
        "application_key": "app-123",
        "correlation": {"application_key": "app-123", "external_id": "safe-ext-1"},
        "phase": "source",
        "artifacts": [
            {"kind": "resume_lineage", "path": "lineage/app-123.json", "sha256": HASH, "schema_version": "0.1"}
        ],
    }
    record.update(overrides)
    return record


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def test_release2_versions_are_reported():
    assert DEFINITION_SCHEMA_VERSION == "0.3"
    assert SCHEMA_VERSION == "0.3"
    assert RUN_RECORD_SCHEMA_VERSION == "0.2"


def test_declared_process_gating_and_source_refs_are_closed():
    schema = load_schema("workflow-definition.schema.json")
    validator = jsonschema.Draft202012Validator(schema)

    valid = _base_definition(declared_processes=[_stage(
        gating={"state": "approval_required", "reason": "operator rollout approval"},
        definition_refs=[{"kind": "script", "path": "producer.py"}],
    )])
    assert list(validator.iter_errors(valid)) == []

    loose_gate = json.loads(json.dumps(valid))
    loose_gate["declared_processes"][0]["gating"]["invented"] = True
    assert any(e.validator == "additionalProperties" for e in validator.iter_errors(loose_gate))

    asserted_runtime_evidence = json.loads(json.dumps(valid))
    asserted_runtime_evidence["declared_processes"][0]["definition_refs"][0]["exists"] = True
    assert any(e.validator == "additionalProperties" for e in validator.iter_errors(asserted_runtime_evidence))

    for unsafe in (
        "/etc/passwd",
        "~/private.txt",
        "../private.txt",
        "nested/../../private.txt",
        "https://example.invalid/x",
        "x?secret=1",
        "x#fragment",
    ):
        escaped = _base_definition(declared_processes=[
            _stage(definition_refs=[{"kind": "config", "path": unsafe}])
        ])
        assert list(validator.iter_errors(escaped)), unsafe


def test_declared_script_ref_cannot_escape_scripts_root_or_follow_outside_symlink(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("private")
    (scripts / "escape.py").symlink_to(outside)

    for unsafe in ("../outside.py", str(outside), "~/outside.py", "escape.py"):
        resolved = resolve_script_ref(scripts, unsafe)
        assert resolved is None or resolved["exists"] is False, unsafe


def test_declared_process_schema_and_semantics_reject_collisions_and_monitor_anchor(tmp_path):
    path = tmp_path / "bad-declared.json"
    bad = _base_definition(
        process_ids=["cron-one"],
        chat_process_id="chat-one",
        anchor_process_id="stage:monitor",
        declared_processes=[
            _stage("stage:producer"),
            _stage("stage:producer", name="duplicate"),
            _stage("stage:monitor", role="monitor"),
            _stage("cron-one", name="cron collision"),
            _stage("chat-one", name="chat collision"),
            _stage("bad/id", name="unsafe id"),
        ],
        data_nodes=[{"node_id": "stage:producer", "label": "collision", "kind": "external", "state": "unknown", "redacted": False}],
    )
    path.write_text(json.dumps(bad))

    envelope = validate_definition_file(path)

    assert envelope["ok"] is False
    pointers = {diag["json_pointer"] for diag in envelope["diagnostics"]}
    assert "/declared_processes/1/process_id" in pointers
    assert "/declared_processes/3/process_id" in pointers
    assert "/declared_processes/4/process_id" in pointers
    assert "/declared_processes/5/process_id" in pointers
    assert "/data_nodes/0/node_id" in pointers
    assert "/anchor_process_id" in pointers
    assert any("monitor" in diag["message"] for diag in envelope["diagnostics"])


def test_r1_edges_load_and_manifest_edges_are_normalized(tmp_path, fixture_profile, fixture_sessions):
    profile = tmp_path / "profile"
    shutil.copytree(fixture_profile, profile)
    cfg = ScanConfig(profile=profile, sessions_dir=fixture_sessions, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    definition = _base_definition(
        workflow_id="legacy-r1",
        process_ids=["scout001", "analysis001"],
        data_nodes=[
            {"node_id": "watchlist", "label": "watchlist", "kind": "json_state", "path": "/Users/testuser/vault/watchlist.json", "state": "unknown", "redacted": False},
        ],
        edges=[{"from": "scout001", "to": "watchlist"}, {"from": "watchlist", "to": "analysis001"}],
    )
    definition.pop("declared_processes")
    _write_json(cfg.workflows_dir / "legacy-r1.json", definition)

    run_scan(cfg)
    manifest = json.loads((cfg.manifests_dir / "legacy-r1.json").read_text())

    assert manifest["schema_version"] == "0.3"
    assert manifest["edges"][0] == {
        "from": "scout001",
        "to": "watchlist",
        "provenance": "legacy_definition",
        "confidence": "low",
        "direction_status": "confirmed",
    }


def test_rescan_removes_stale_unindexed_single_manifests(tmp_path, fixture_profile, fixture_sessions):
    profile = tmp_path / "profile"
    shutil.copytree(fixture_profile, profile)
    cfg = ScanConfig(profile=profile, sessions_dir=fixture_sessions, out_dir=tmp_path / "out")

    run_scan(cfg)
    stale_single = cfg.manifests_dir / "single-scout001.json"
    assert stale_single.exists()

    cfg.workflows_dir.mkdir(parents=True, exist_ok=True)
    _write_json(cfg.workflows_dir / "confirmed-scout.json", _base_definition(
        workflow_id="confirmed-scout",
        process_ids=["scout001"],
        anchor_process_id="scout001",
    ))
    run_scan(cfg)

    assert (cfg.manifests_dir / "confirmed-scout.json").exists()
    assert not stale_single.exists()


def test_declared_stage_without_run_record_is_visible_as_never_run(tmp_path, fixture_profile, fixture_sessions):
    profile = tmp_path / "profile"
    shutil.copytree(fixture_profile, profile)
    cfg = ScanConfig(profile=profile, sessions_dir=fixture_sessions, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    definition = _base_definition(
        workflow_id="declared-never-run",
        declared_processes=[_stage("stage:producer")],
        anchor_process_id="stage:producer",
    )
    _write_json(cfg.workflows_dir / "declared-never-run.json", definition)

    run_scan(cfg)
    manifest = json.loads((cfg.manifests_dir / "declared-never-run.json").read_text())

    proc = manifest["processes"][0]
    assert proc["process_id"] == "stage:producer"
    assert proc["type"] == "stage"
    assert proc["role"] == "producer"
    assert proc["gating"] is None
    assert proc["evidence_contract"] == {"source": "run_record"}
    assert proc["status"] == "never_run"
    assert proc["runs"] == []
    assert any(f["type"] == "never_run" and f["process_id"] == "stage:producer" for f in manifest["health_findings"])


def test_partial_temp_run_record_is_ignored_but_fail_visible(tmp_path, fixture_profile, fixture_sessions):
    profile = tmp_path / "profile"
    shutil.copytree(fixture_profile, profile)
    partial = profile / "run-records" / "stage:producer" / ".declared-run.json.123.tmp"
    partial.parent.mkdir(parents=True)
    partial.write_text('{"schema_version":"0.2"')
    cfg = ScanConfig(profile=profile, sessions_dir=fixture_sessions, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    _write_json(cfg.workflows_dir / "partial.json", _base_definition(
        workflow_id="partial-record",
        declared_processes=[_stage("stage:producer")],
        anchor_process_id="stage:producer",
    ))

    run_scan(cfg)
    manifest = json.loads((cfg.manifests_dir / "partial-record.json").read_text())

    assert manifest["processes"][0]["runs"] == []
    assert any(
        finding["type"] == "non_conforming_process"
        and "partial run-record temp file ignored" in finding["message"]
        for finding in manifest["health_findings"]
    )


def test_declared_stage_valid_run_record_v02_exposes_only_safe_metadata(tmp_path, fixture_profile, fixture_sessions):
    profile = tmp_path / "profile"
    shutil.copytree(fixture_profile, profile)
    _write_json(profile / "run-records" / "stage:producer" / "declared-run.json", _run_record_v02())
    cfg = ScanConfig(profile=profile, sessions_dir=fixture_sessions, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    definition = _base_definition(
        workflow_id="declared-record",
        declared_processes=[_stage("stage:producer")],
        anchor_process_id="stage:producer",
    )
    _write_json(cfg.workflows_dir / "declared-record.json", definition)

    run_scan(cfg)
    manifest = json.loads((cfg.manifests_dir / "declared-record.json").read_text())

    proc = manifest["processes"][0]
    assert proc["conforming"] is True
    run = proc["runs"][0]
    assert run["application_key"] == "app-123"
    assert run["phase"] == "source"
    assert run["correlation"] == {"application_key": "app-123", "external_id": "safe-ext-1"}
    assert run["artifacts"] == [{"kind": "resume_lineage", "path": "lineage/app-123.json", "sha256": HASH, "schema_version": "0.1"}]
    assert "content" not in json.dumps(run)
    assert "body" not in json.dumps(run)


def test_non_linkedin_rich_stage_fixture_links_generic_emitted_record(tmp_path, fixture_profile, fixture_sessions):
    repo = Path(__file__).resolve().parents[2]
    definition_path = repo / "examples/workflows/industry-analysis-rich-stage.sanitized.json"
    record_path = repo / "examples/run-records/industry-analysis-compiler.sanitized.json"

    envelope = validate_definition_file(definition_path)
    assert envelope["ok"] is True
    record_payload = json.loads(record_path.read_text(encoding="utf-8"))
    assert "application_key" not in record_payload
    assert list(jsonschema.Draft202012Validator(load_schema("run-record.schema.json")).iter_errors(record_payload)) == []

    profile = tmp_path / "profile"
    shutil.copytree(fixture_profile, profile)
    emitted = profile / "run-records" / "stage:industry-analysis-compiler" / record_path.name
    emitted.parent.mkdir(parents=True)
    shutil.copy2(record_path, emitted)
    cfg = ScanConfig(profile=profile, sessions_dir=fixture_sessions, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    shutil.copy2(definition_path, cfg.workflows_dir / definition_path.name)

    run_scan(cfg)
    manifest = json.loads((cfg.manifests_dir / "industry-analysis-rich-stage.json").read_text(encoding="utf-8"))
    processes = {process["process_id"]: process for process in manifest["processes"]}
    compiler = processes["stage:industry-analysis-compiler"]
    assert compiler["conforming"] is True
    assert compiler["runs"][0]["run_id"] == "industry-compiler-run-001"
    assert compiler["runs"][0]["phase"] == "transform"
    assert compiler["runs"][0]["application_key"] is None
    assert processes["stage:industry-watchlist-scout"]["status"] == "never_run"
    assert processes["stage:industry-publish-gate"]["status"] == "never_run"
    links = {link["process_id"]: link for link in manifest["workflow_runs"][0]["links"]}
    assert links["stage:industry-analysis-compiler"] == {
        "process_id": "stage:industry-analysis-compiler",
        "run_id": "industry-compiler-run-001",
        "link": "anchor",
    }
    assert links["stage:industry-watchlist-scout"] == {
        "process_id": "stage:industry-watchlist-scout",
        "run_id": None,
        "link": "missing",
    }
    assert "stage:industry-publish-gate" not in links


def test_v02_artifact_path_creates_solid_lineage_link():
    source = {
        "process_id": "stage:source",
        "type": "stage",
        "role": "source",
        "runs": [{
            "run_id": "source-run",
            "started_at": "2026-07-17T10:00:00Z",
            "ended_at": "2026-07-17T10:01:00Z",
            "status": "ok",
            "evidence": {"source": "run_record"},
            "artifacts": [{
                "kind": "generic",
                "path": "state/handoff.json",
                "sha256": HASH,
                "schema_version": "0.1",
            }],
        }],
    }
    anchor = {
        "process_id": "stage:anchor",
        "type": "stage",
        "role": "producer",
        "runs": [{
            "run_id": "anchor-run",
            "started_at": "2026-07-17T10:02:00Z",
            "ended_at": "2026-07-17T10:03:00Z",
            "status": "ok",
        }],
    }
    edges = [
        {"from": "stage:source", "to": "handoff", "direction_status": "confirmed"},
        {"from": "handoff", "to": "stage:anchor", "direction_status": "confirmed"},
    ]
    data_nodes = [{"node_id": "handoff", "path": "state/handoff.json"}]

    workflow_runs, _ = build_workflow_runs("artifact-lineage", [source, anchor], edges, data_nodes, "stage:anchor")
    links = {link["process_id"]: link for link in workflow_runs[0]["links"]}
    assert links["stage:source"]["link"] == "linked"


def test_unresolved_edges_do_not_create_solid_lineage_links(tmp_path, fixture_profile, fixture_sessions):
    profile = tmp_path / "profile"
    shutil.copytree(fixture_profile, profile)
    _write_json(profile / "run-records" / "stage:source" / "source-run.json", _run_record_v02("source-run", "stage:source", artifacts=[]))
    _write_json(profile / "run-records" / "stage:sink" / "sink-run.json", _run_record_v02("sink-run", "stage:sink", phase="submit", artifacts=[]))
    cfg = ScanConfig(profile=profile, sessions_dir=fixture_sessions, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    definition = _base_definition(
        workflow_id="unresolved-lineage",
        declared_processes=[_stage("stage:source", role="source"), _stage("stage:sink", role="submitter")],
        anchor_process_id="stage:sink",
        data_nodes=[{"node_id": "handoff", "label": "handoff", "kind": "json_state", "path": "handoff.json", "state": "unknown", "redacted": False}],
        edges=[
            {"from": "stage:source", "to": "handoff", "provenance": "definition", "confidence": "low", "direction_status": "unresolved"},
            {"from": "handoff", "to": "stage:sink", "provenance": "definition", "confidence": "low", "direction_status": "unresolved"},
        ],
    )
    _write_json(cfg.workflows_dir / "unresolved-lineage.json", definition)

    run_scan(cfg)
    manifest = json.loads((cfg.manifests_dir / "unresolved-lineage.json").read_text())

    wr = manifest["workflow_runs"][0]
    assert wr["links"] == [{"process_id": "stage:sink", "run_id": "sink-run", "link": "anchor"}]


def test_run_record_schema_accepts_v01_and_v02_and_rejects_privacy_leaks(tmp_path):
    schema = load_schema("run-record.schema.json")
    validator = jsonschema.Draft202012Validator(schema)
    v02_schema = {**schema["$defs"]["RunRecord02"], "$defs": schema["$defs"]}
    v02_validator = jsonschema.Draft202012Validator(v02_schema)
    v01 = {
        "schema_version": "0.1",
        "run_id": "old",
        "process_id": "p1",
        "started_at": "2026-07-05T20:01:17Z",
        "status": "ok",
        "outputs": ["safe/path.json"],
    }
    assert list(validator.iter_errors(v01)) == []
    assert list(validator.iter_errors(_run_record_v02())) == []

    generic_non_linkedin = _run_record_v02()
    generic_non_linkedin.pop("application_key")
    generic_non_linkedin.pop("correlation")
    assert list(v02_validator.iter_errors(generic_non_linkedin)) == []

    bad_hash = _run_record_v02()
    bad_hash["artifacts"][0]["sha256"] = "short"
    assert any(e.json_path.endswith("sha256") for e in v02_validator.iter_errors(bad_hash))

    bad_extra = _run_record_v02()
    bad_extra["artifacts"][0]["body"] = "raw resume text"
    assert any(e.validator == "additionalProperties" for e in v02_validator.iter_errors(bad_extra))

    bad_url = _run_record_v02()
    bad_url["artifacts"][0]["path"] = "https://example.invalid/lineage.json?token=secret"
    assert any(e.json_path.endswith("path") for e in v02_validator.iter_errors(bad_url))

    denylisted = {
        "steps": [{"name": "human_action", "status": "ok", "detail": "raw confirmation evidence"}],
        "error": {"message": "raw application answer"},
        "inputs": ["/Users/private/raw_resume.txt"],
        "outputs": ["https://example.invalid/out?token=secret"],
        "model": "private-model-routing",
        "toolsets": ["browser"],
        "human_action": "clicked submit",
        "confirmation_evidence": "raw page text",
        "answer": "private application answer",
        "request_body": "secret body",
        "browser_storage": "cookie value",
        "page_title": "private title",
        "reason": "body-like explanation",
    }
    for key, value in denylisted.items():
        leaked = _run_record_v02()
        leaked[key] = value
        assert any(e.validator == "additionalProperties" for e in v02_validator.iter_errors(leaked)), key

    rec_path = tmp_path / "run-records" / "stage:producer" / "declared-run.json"
    _write_json(rec_path, _run_record_v02())
    parsed = parse_run_record(rec_path)
    assert parsed["_invalid"] is None
    assert parsed["application_key"] == "app-123"
    assert parsed["artifacts"][0]["sha256"] == HASH


def test_non_object_run_records_degrade_to_invalid_findings(tmp_path):
    for index, payload in enumerate(([], "string", 42, None)):
        path = tmp_path / "run-records" / "stage:producer" / f"bad-{index}.json"
        _write_json(path, payload)
        parsed = parse_run_record(path)
        assert parsed["status"] == "unknown"
        assert "JSON object" in parsed["_invalid"]


def test_run_record_v02_rejects_unsafe_paths_and_inconsistent_identity(tmp_path):
    schema = load_schema("run-record.schema.json")
    v02_schema = {**schema["$defs"]["RunRecord02"], "$defs": schema["$defs"]}
    validator = jsonschema.Draft202012Validator(v02_schema)
    for unsafe in (
        "/absolute/lineage.json",
        "~/private/lineage.json",
        "../escape.json",
        "lineage/../../escape.json",
        "lineage\\escape.json",
        "lineage/has space.json",
        "lineage/has\nnewline.json",
        "https://example.invalid/lineage.json",
        "lineage/app.json?token=secret",
        "lineage/app.json#fragment",
    ):
        record = _run_record_v02()
        record["artifacts"][0]["path"] = unsafe
        assert list(validator.iter_errors(record)), unsafe

    mismatched_process = tmp_path / "run-records" / "stage:producer" / "mismatch.json"
    _write_json(mismatched_process, _run_record_v02(process_id="stage:other"))
    assert "process_id" in str(parse_run_record(mismatched_process)["_invalid"])

    mismatched_application = tmp_path / "run-records" / "stage:producer" / "correlation.json"
    record = _run_record_v02()
    record["correlation"]["application_key"] = "different-app"
    _write_json(mismatched_application, record)
    assert "application_key" in str(parse_run_record(mismatched_application)["_invalid"])


def test_disconnected_unresolved_and_monitor_never_run_stages_do_not_block_status():
    anchor = {
        "process_id": "anchor",
        "type": "cron",
        "role": None,
        "runs": [{"run_id": "anchor-1", "started_at": "2026-07-17T10:00:00Z", "ended_at": "2026-07-17T10:01:00Z", "status": "ok"}],
    }
    worker = {"process_id": "stage:worker", "type": "stage", "role": "worker", "runs": []}
    monitor = {"process_id": "stage:monitor", "type": "stage", "role": "monitor", "runs": []}

    runs, _ = build_workflow_runs("wf", [anchor, worker], [], [], "anchor")
    assert runs[0]["status"] == "ok"

    unresolved = [{"from": "anchor", "to": "stage:worker", "direction_status": "unresolved"}]
    runs, _ = build_workflow_runs("wf", [anchor, worker], unresolved, [], "anchor")
    assert runs[0]["status"] == "ok"

    monitor_edge = [{"from": "anchor", "to": "stage:monitor", "direction_status": "confirmed"}]
    runs, _ = build_workflow_runs("wf", [anchor, monitor], monitor_edge, [], "anchor")
    assert runs[0]["status"] == "ok"

    blocking_edge = [{"from": "anchor", "to": "stage:worker", "direction_status": "confirmed"}]
    runs, _ = build_workflow_runs("wf", [anchor, worker], blocking_edge, [], "anchor")
    assert runs[0]["status"] == "in_progress"


def test_resume_lineage_schema_is_strict_and_metadata_only():
    schema = load_schema("resume-lineage.schema.json")
    validator = jsonschema.Draft202012Validator(schema)
    valid = {
        "schema_version": "0.1",
        "application_key": "app-123",
        "source_master": {"id": "master-1", "name": "Master Resume"},
        "job_description": {"path": "inputs/jd.txt", "sha256": HASH},
        "evidence_map": {"path": "evidence/app-123.json", "sha256": HASH},
        "positioning": {"role": "AI Engineer", "company": "ExampleCo", "level": "senior", "location": "remote"},
        "google_doc": {"id_or_url_safe_identifier": "docs-document-id"},
        "pdf": {"path": "outputs/app-123.pdf", "sha256": HASH, "page_count": 1},
        "registry": {"path": "registry/applications.json", "sha256": HASH},
        "evaluation": {"score": 0.92, "status": "pass"},
        "failure": {"code": None},
        "generated_at": "2026-07-05T20:01:17Z",
        "verified_at": "2026-07-05T20:02:00Z",
    }
    assert list(validator.iter_errors(valid)) == []

    extra = dict(valid, resume_body="raw resume")
    assert any(e.validator == "additionalProperties" for e in validator.iter_errors(extra))

    bad_hash = json.loads(json.dumps(valid))
    bad_hash["pdf"]["sha256"] = "abc"
    assert any(e.json_path == "$.pdf.sha256" for e in validator.iter_errors(bad_hash))

    unsafe_doc = json.loads(json.dumps(valid))
    unsafe_doc["google_doc"]["id_or_url_safe_identifier"] = "https://docs.google.com/document/d/abc?usp=sharing"
    assert any(e.json_path == "$.google_doc.id_or_url_safe_identifier" for e in validator.iter_errors(unsafe_doc))

    unsafe_path = json.loads(json.dumps(valid))
    unsafe_path["job_description"]["path"] = "inputs/jd.txt?query=secret"
    assert any(e.json_path == "$.job_description.path" for e in validator.iter_errors(unsafe_path))

    for field in ("job_description", "evidence_map", "pdf", "registry"):
        home_relative = json.loads(json.dumps(valid))
        home_relative[field]["path"] = "~/private/source.json"
        assert list(validator.iter_errors(home_relative)), field

    for unsafe in ("/private/jd.txt", "../jd.txt", "inputs/../../jd.txt", "inputs\\jd.txt", "inputs/has space.txt", "inputs/jd.txt#fragment"):
        candidate = json.loads(json.dumps(valid))
        candidate["job_description"]["path"] = unsafe
        assert list(validator.iter_errors(candidate)), unsafe
