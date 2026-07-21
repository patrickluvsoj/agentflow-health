"""Release 3 — safe automated scaffold generation (evolves the proposer).

The scaffolder turns a read-only selection of cron ids (+ optional skill/script
refs and state roots) into a strict, schema-valid WorkflowDefinition draft with
explicit provenance/confidence per inferred member, path, and edge. Direction is
never fabricated: inferred edges stay `unresolved`. Dry-run is deterministic and
cannot mutate; apply refuses to overwrite a confirmed definition without an
explicit matching precondition digest.
"""
import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from agentflow_health.cli import main
from agentflow_health.config import ScanConfig, load_schema
from agentflow_health.definition_loader import validate_definition_data
from agentflow_health import proposer as scaffolder


def _canonical(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True)


def _validator():
    return jsonschema.Draft202012Validator(load_schema("workflow-definition.schema.json"))


def test_build_scaffold_emits_schema_valid_definition_with_provenance(fixture_profile):
    cfg = ScanConfig(profile=fixture_profile)
    result = scaffolder.build_scaffold(
        cfg,
        workflow_id="scout-analysis-scaffold",
        cron_ids=["scout001", "analysis001"],
    )

    assert result.diagnostics == []
    definition = result.definition
    # strict schema + internal-reference validity
    assert list(_validator().iter_errors(definition)) == []
    assert validate_definition_data(definition, Path("draft.json"))["ok"] is True

    assert definition["workflow_id"] == "scout-analysis-scaffold"
    assert definition["status"] == "proposed"
    assert definition["source_system"] == "hermes_cron"
    assert definition["process_ids"] == ["analysis001", "scout001"]
    # direction is never fabricated for inferred cron topology
    for edge in definition["edges"]:
        assert edge["provenance"] == "inferred"
        assert edge["confidence"] == "unknown"
        assert edge["direction_status"] == "unresolved"

    prov = {p["target"]: p for p in result.provenance}
    assert prov["scout001"]["provenance"] == "declared"
    assert prov["analysis001"]["provenance"] == "declared"
    assert all(p["provenance"] == "derived" for p in result.provenance if p["kind"] == "data_node")


def test_build_scaffold_is_deterministic_byte_for_byte(fixture_profile):
    cfg = ScanConfig(profile=fixture_profile)
    a = scaffolder.build_scaffold(cfg, workflow_id="wf", cron_ids=["analysis001", "scout001"])
    b = scaffolder.build_scaffold(cfg, workflow_id="wf", cron_ids=["scout001", "analysis001"])
    # member order in the request must not change the output
    assert _canonical(a.definition) == _canonical(b.definition)
    assert scaffolder.canonical_json(a.definition) == scaffolder.canonical_json(b.definition)


def test_build_scaffold_unknown_cron_is_unresolved_diagnostic_not_silent(fixture_profile):
    cfg = ScanConfig(profile=fixture_profile)
    result = scaffolder.build_scaffold(cfg, workflow_id="wf", cron_ids=["scout001", "ghost999"])
    codes = {d["code"] for d in result.diagnostics}
    assert "AFH-SCAFFOLD-UNRESOLVED-CRON" in codes
    # the unresolved id is not silently invented into membership
    assert "ghost999" not in result.definition["process_ids"]
    assert result.definition["process_ids"] == ["scout001"]


@pytest.mark.parametrize("jobs_payload", [None, "{"])
def test_scaffold_fails_closed_when_cron_inventory_is_unavailable(
    tmp_path, jobs_payload,
):
    profile = tmp_path / "profile"
    if jobs_payload is not None:
        jobs_file = profile / "cron" / "jobs.json"
        jobs_file.parent.mkdir(parents=True)
        jobs_file.write_text(jobs_payload)
    cfg = ScanConfig(profile=profile, out_dir=tmp_path / "out")
    target = cfg.workflows_dir / "inventory-unavailable.json"

    outcome = scaffolder.scaffold(
        cfg, workflow_id="inventory-unavailable",
        cron_ids=["selected-cron"], apply=True,
    )

    assert outcome["exit_code"] == 1
    assert outcome["written"] is False
    assert outcome["path"] is None
    assert any(d["code"] == "AFH-SCAFFOLD-CRON-SOURCE" for d in outcome["diagnostics"])
    assert not target.exists()


def test_scaffold_fails_closed_when_cron_inventory_read_raises(
    tmp_path, monkeypatch,
):
    cfg = ScanConfig(profile=tmp_path / "profile", out_dir=tmp_path / "out")

    def unreadable(_path):
        raise OSError("simulated unreadable cron inventory")

    monkeypatch.setattr(scaffolder, "load_jobs", unreadable)
    outcome = scaffolder.scaffold(
        cfg, workflow_id="inventory-unreadable",
        cron_ids=["selected-cron"], apply=True,
    )

    assert outcome["exit_code"] == 1
    assert outcome["written"] is False
    assert outcome["path"] is None
    assert outcome["diagnostics"][0]["code"] == "AFH-SCAFFOLD-CRON-SOURCE"
    assert not (cfg.workflows_dir / "inventory-unreadable.json").exists()


@pytest.mark.parametrize("script_ref, make_symlink", [
    ("../../outside.py", False),
    ("escaping-link.py", True),
])
def test_scaffold_rejects_cron_script_refs_outside_scripts_root(
    tmp_path, script_ref, make_symlink,
):
    profile = tmp_path / "profile"
    scripts_dir = profile / "scripts"
    scripts_dir.mkdir(parents=True)
    outside = tmp_path / "outside.py"
    leaked_path = "/Users/testuser/private/leak.json"
    outside.write_text(f'STATE = "{leaked_path}"\n')
    if make_symlink:
        (scripts_dir / script_ref).symlink_to(outside)
    jobs_file = profile / "cron" / "jobs.json"
    jobs_file.parent.mkdir(parents=True)
    jobs_file.write_text(json.dumps({"jobs": [
        {"id": "cron-a", "script": script_ref},
        {"id": "cron-b", "script": script_ref},
    ]}))
    cfg = ScanConfig(profile=profile, out_dir=tmp_path / "out")
    target = cfg.workflows_dir / "unsafe-script-ref.json"

    outcome = scaffolder.scaffold(
        cfg, workflow_id="unsafe-script-ref",
        cron_ids=["cron-a", "cron-b"], apply=True,
    )

    assert outcome["exit_code"] == 1
    assert outcome["written"] is False
    assert outcome["path"] is None
    assert any(d["code"] == "AFH-SCAFFOLD-SCRIPT-REF" for d in outcome["diagnostics"])
    assert leaked_path not in json.dumps(outcome["definition"])
    assert not target.exists()


@pytest.mark.parametrize("target_kind", ["missing", "directory"])
def test_scaffold_rejects_missing_or_nonregular_cron_script_target(
    tmp_path, target_kind,
):
    profile = tmp_path / "profile"
    scripts_dir = profile / "scripts"
    scripts_dir.mkdir(parents=True)
    script_ref = "not-a-script"
    if target_kind == "directory":
        (scripts_dir / script_ref).mkdir()
    jobs_file = profile / "cron" / "jobs.json"
    jobs_file.parent.mkdir(parents=True)
    jobs_file.write_text(json.dumps({"jobs": [
        {"id": "cron-a", "script": script_ref},
    ]}))
    cfg = ScanConfig(profile=profile, out_dir=tmp_path / "out")

    outcome = scaffolder.scaffold(
        cfg, workflow_id="invalid-script-target",
        cron_ids=["cron-a"], apply=True,
    )

    assert outcome["exit_code"] == 1
    assert outcome["written"] is False
    assert outcome["path"] is None
    assert any(d["code"] == "AFH-SCAFFOLD-SCRIPT-REF" for d in outcome["diagnostics"])
    assert not cfg.out_dir.exists()


def test_explicit_state_root_is_declared_while_discovered_path_is_derived(fixture_profile):
    cfg = ScanConfig(profile=fixture_profile)
    result = scaffolder.build_scaffold(
        cfg,
        workflow_id="wf",
        cron_ids=["scout001", "analysis001"],
        state_roots=["state/operator-selected.json"],
    )
    by_path = {
        node["path"]: next(p for p in result.provenance if p["target"] == node["node_id"])
        for node in result.definition["data_nodes"]
    }
    assert by_path["state/operator-selected.json"] == {
        "target": next(n["node_id"] for n in result.definition["data_nodes"] if n["path"] == "state/operator-selected.json"),
        "kind": "data_node",
        "provenance": "declared",
        "confidence": "high",
    }
    assert by_path["/Users/testuser/vault/watchlist.json"]["provenance"] == "derived"


def test_script_and_skill_slug_collision_remains_explicit(fixture_profile):
    result = scaffolder.build_scaffold(
        ScanConfig(profile=fixture_profile),
        workflow_id="wf",
        cron_ids=["scout001"],
        scripts=["same.py"],
        skills=["same"],
    )
    ids = [stage["process_id"] for stage in result.definition["declared_processes"]]
    assert ids == ["stage:script-same", "stage:skill-same"]


def test_unsafe_workflow_id_fails_before_target_construction(tmp_path, fixture_profile):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    outcome = scaffolder.scaffold(
        cfg, workflow_id="../../../escape", cron_ids=["scout001"], apply=True,
    )
    assert outcome["exit_code"] == 1
    assert outcome["path"] is None
    assert outcome["written"] is False
    assert not (tmp_path / "escape.json").exists()


def test_dry_run_never_mutates_and_returns_diff(tmp_path, fixture_profile, capsys):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "wf.json"
    existing = {
        "workflow_id": "wf", "name": "Existing", "status": "confirmed",
        "source_system": "hermes_cron", "process_ids": ["scout001"],
        "data_nodes": [], "edges": [],
    }
    target.write_text(_canonical(existing))
    before = target.read_bytes()

    outcome = scaffolder.scaffold(
        cfg, workflow_id="wf", cron_ids=["scout001", "analysis001"], apply=False,
    )
    assert outcome["mode"] == "dry-run"
    assert outcome["written"] is False
    assert outcome["exit_code"] == 0
    assert outcome["diff"]  # unified diff against the existing confirmed file
    assert outcome["precondition_digest"] == hashlib.sha256(before).hexdigest()
    assert target.read_bytes() == before  # untouched


def test_apply_writes_a_brand_new_definition(tmp_path, fixture_profile):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    outcome = scaffolder.scaffold(
        cfg, workflow_id="fresh", cron_ids=["scout001", "analysis001"], apply=True,
    )
    assert outcome["written"] is True
    assert outcome["exit_code"] == 0
    written = cfg.workflows_dir / "fresh.json"
    assert written.exists()
    on_disk = json.loads(written.read_text())
    assert on_disk["workflow_id"] == "fresh"
    # written bytes are the canonical form
    assert written.read_text() == scaffolder.canonical_json(outcome["definition"])


def test_atomic_write_rechecks_confirmed_digest_before_replace(tmp_path):
    target = tmp_path / "wf.json"
    target.write_text("confirmed bytes")
    before = target.read_bytes()

    with pytest.raises(scaffolder.DigestPreconditionChanged):
        scaffolder._atomic_write(target, "replacement", expected_digest="0" * 64)

    assert target.read_bytes() == before
    assert not list(tmp_path.glob(".wf.json.*.tmp"))


def test_apply_blocks_concurrent_creation_when_target_was_absent(
    tmp_path, fixture_profile, monkeypatch,
):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    target = cfg.workflows_dir / "race-new.json"
    concurrent = _canonical({
        "workflow_id": "race-new", "name": "Concurrent confirmed",
        "status": "confirmed", "source_system": "hermes_cron",
        "process_ids": ["scout001"], "data_nodes": [], "edges": [],
    })
    real_atomic_write = scaffolder._atomic_write

    def inject_creation(path, text, **kwargs):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(concurrent)
        return real_atomic_write(path, text, **kwargs)

    monkeypatch.setattr(scaffolder, "_atomic_write", inject_creation)
    outcome = scaffolder.scaffold(
        cfg, workflow_id="race-new", cron_ids=["scout001", "analysis001"], apply=True,
    )

    assert outcome["exit_code"] == 3
    assert outcome["written"] is False
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-002"
    assert target.read_text() == concurrent


def test_apply_blocks_concurrent_drift_of_existing_proposed_definition(
    tmp_path, fixture_profile, monkeypatch,
):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "race-proposed.json"
    initial = _canonical({
        "workflow_id": "race-proposed", "name": "Initial proposed",
        "status": "proposed", "source_system": "hermes_cron",
        "process_ids": ["scout001"], "data_nodes": [], "edges": [],
    })
    concurrent = _canonical({
        "workflow_id": "race-proposed", "name": "Concurrent proposed",
        "status": "proposed", "source_system": "hermes_cron",
        "process_ids": ["analysis001"], "data_nodes": [], "edges": [],
    })
    target.write_text(initial)
    real_atomic_write = scaffolder._atomic_write

    def inject_drift(path, text, **kwargs):
        path.write_text(concurrent)
        return real_atomic_write(path, text, **kwargs)

    monkeypatch.setattr(scaffolder, "_atomic_write", inject_drift)
    outcome = scaffolder.scaffold(
        cfg, workflow_id="race-proposed",
        cron_ids=["scout001", "analysis001"], apply=True,
    )

    assert outcome["exit_code"] == 3
    assert outcome["written"] is False
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-002"
    assert target.read_text() == concurrent


@pytest.mark.parametrize("status", ["proposed", "confirmed"])
def test_apply_atomic_exchange_rolls_back_drift_inside_commit(
    tmp_path, fixture_profile, monkeypatch, status,
):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "race-exchange.json"
    initial = _canonical({
        "workflow_id": "race-exchange", "name": "Reviewed bytes",
        "status": status, "source_system": "hermes_cron",
        "process_ids": ["scout001"], "data_nodes": [], "edges": [],
    })
    concurrent = _canonical({
        "workflow_id": "race-exchange", "name": "Concurrent bytes",
        "status": status, "source_system": "hermes_cron",
        "process_ids": ["analysis001"], "data_nodes": [], "edges": [],
    })
    target.write_text(initial)
    expected = hashlib.sha256(initial.encode()).hexdigest()
    real_exchange = scaffolder._atomic_exchange
    injected = False

    def inject_inside_commit(source, destination):
        nonlocal injected
        if not injected:
            destination.write_text(concurrent)
            injected = True
        return real_exchange(source, destination)

    monkeypatch.setattr(scaffolder, "_atomic_exchange", inject_inside_commit)
    outcome = scaffolder.scaffold(
        cfg, workflow_id="race-exchange",
        cron_ids=["scout001", "analysis001"], apply=True,
        expect_digest=expected if status == "confirmed" else None,
    )

    assert outcome["exit_code"] == 3
    assert outcome["written"] is False
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-002"
    assert target.read_text() == concurrent


def test_apply_maps_filesystem_failure_to_operational_exit_one(
    tmp_path, fixture_profile, monkeypatch,
):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    target = cfg.workflows_dir / "io-failure.json"

    def fail_write(*args, **kwargs):
        raise OSError("simulated filesystem failure")

    monkeypatch.setattr(scaffolder, "_atomic_write", fail_write)
    outcome = scaffolder.scaffold(
        cfg, workflow_id="io-failure", cron_ids=["scout001"], apply=True,
    )

    assert outcome["exit_code"] == 1
    assert outcome["written"] is False
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-004"
    assert not target.exists()


def test_apply_temp_allocation_failure_removes_new_output_directories(
    tmp_path, fixture_profile, monkeypatch, capsys,
):
    out = tmp_path / "new-out"

    def fail_mkstemp(*args, **kwargs):
        raise OSError("simulated temp allocation failure")

    monkeypatch.setattr(scaffolder.tempfile, "mkstemp", fail_mkstemp)
    rc = main([
        "scaffold", "--profile", str(fixture_profile), "--out", str(out),
        "--workflow-id", "temp-allocation-failure", "--crons", "scout001",
        "--apply", "--json",
    ])
    envelope = json.loads(capsys.readouterr().out)

    assert rc == 1
    assert envelope["diagnostics"][0]["code"] == "AFH-APPLY-004"
    assert envelope["written"] is False
    assert not out.exists()


def test_apply_refuses_to_overwrite_confirmed_without_expect_digest(tmp_path, fixture_profile):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "wf.json"
    confirmed = {
        "workflow_id": "wf", "name": "Hand-edited", "status": "confirmed",
        "source_system": "hermes_cron", "process_ids": ["scout001"],
        "data_nodes": [], "edges": [],
    }
    target.write_text(_canonical(confirmed))
    before = target.read_bytes()

    outcome = scaffolder.scaffold(
        cfg, workflow_id="wf", cron_ids=["scout001", "analysis001"], apply=True,
    )
    assert outcome["written"] is False
    assert outcome["exit_code"] == 3
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-001"
    assert target.read_bytes() == before


def test_apply_refuses_to_overwrite_malformed_existing_file(tmp_path, fixture_profile):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "wf.json"
    target.write_text('{"workflow_id":"wf",')
    before = target.read_bytes()

    outcome = scaffolder.scaffold(
        cfg, workflow_id="wf", cron_ids=["scout001"], apply=True,
    )
    assert outcome["written"] is False
    assert outcome["exit_code"] == 3
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-003"
    assert target.read_bytes() == before


def test_apply_refuses_to_overwrite_parseable_but_schema_invalid_existing_file(
    tmp_path, fixture_profile,
):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "wf.json"
    target.write_text(json.dumps({"workflow_id": "wf", "status": "proposed"}))
    before = target.read_bytes()

    outcome = scaffolder.scaffold(
        cfg, workflow_id="wf", cron_ids=["scout001"], apply=True,
    )
    assert outcome["written"] is False
    assert outcome["exit_code"] == 3
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-003"
    assert target.read_bytes() == before


def test_apply_refuses_to_overwrite_non_utf8_existing_file(tmp_path, fixture_profile):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "wf.json"
    target.write_bytes(b"\xff\xfeprivate")
    before = target.read_bytes()

    outcome = scaffolder.scaffold(
        cfg, workflow_id="wf", cron_ids=["scout001"], apply=True,
    )
    assert outcome["written"] is False
    assert outcome["exit_code"] == 3
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-003"
    assert target.read_bytes() == before


def test_apply_with_stale_digest_is_blocked_as_drift(tmp_path, fixture_profile):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "wf.json"
    confirmed = {
        "workflow_id": "wf", "name": "Hand-edited", "status": "confirmed",
        "source_system": "hermes_cron", "process_ids": ["scout001"],
        "data_nodes": [], "edges": [],
    }
    target.write_text(_canonical(confirmed))

    outcome = scaffolder.scaffold(
        cfg, workflow_id="wf", cron_ids=["scout001", "analysis001"], apply=True,
        expect_digest="0" * 64,
    )
    assert outcome["written"] is False
    assert outcome["exit_code"] == 3
    assert outcome["diagnostics"][0]["code"] == "AFH-APPLY-002"
    assert outcome["diff"]


def test_apply_with_matching_digest_overwrites(tmp_path, fixture_profile):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    cfg.workflows_dir.mkdir(parents=True)
    target = cfg.workflows_dir / "wf.json"
    confirmed = {
        "workflow_id": "wf", "name": "Hand-edited", "status": "confirmed",
        "source_system": "hermes_cron", "process_ids": ["scout001"],
        "data_nodes": [], "edges": [],
    }
    current_bytes = _canonical(confirmed).encode()
    target.write_text(_canonical(confirmed))
    digest = hashlib.sha256(current_bytes).hexdigest()

    outcome = scaffolder.scaffold(
        cfg, workflow_id="wf", cron_ids=["scout001", "analysis001"], apply=True,
        expect_digest=digest,
    )
    assert outcome["written"] is True
    assert outcome["exit_code"] == 0
    assert json.loads(target.read_text())["status"] == "proposed"


def test_rich_stage_suggestions_are_dry_run_only_until_gate_opens(tmp_path, fixture_profile):
    cfg = ScanConfig(profile=fixture_profile, out_dir=tmp_path / "out")
    # gate status is a repo-corpus capability, independent of this invocation
    gate = scaffolder.rich_stage_gate_status()
    dry = scaffolder.scaffold(
        cfg, workflow_id="rich", cron_ids=["scout001"],
        scripts=["scout.py"], skills=["industry-business-analysis"], apply=False,
    )
    # dry-run always surfaces declared-stage suggestions
    assert dry["definition"].get("declared_processes")
    assert any(p["kind"] == "declared_process" for p in dry["provenance"])

    applied = scaffolder.scaffold(
        cfg, workflow_id="rich", cron_ids=["scout001"],
        scripts=["scout.py"], skills=["industry-business-analysis"], apply=True,
    )
    if gate["open"]:
        assert applied["definition"].get("declared_processes")
    else:
        # never apply inferred internal stages while the gate is closed; do not
        # silently write a reduced cron-only definition either.
        assert applied["exit_code"] == 3
        assert applied["written"] is False
        assert applied["definition"].get("declared_processes")
        assert any(d["code"] == "AFH-SCAFFOLD-RICH-GATED" for d in applied["diagnostics"])


def test_rich_stage_gate_opens_only_with_full_fixture_corpus():
    status = scaffolder.rich_stage_gate_status()
    assert set(status["criteria"]) == {
        "declared_stage", "conforming_v02_record", "confirmed_edge",
        "unresolved_edge", "redaction_sensitive_artifact",
    }
    # gate is open iff every criterion is met by one shipped non-LinkedIn fixture
    assert status["open"] == all(status["criteria"].values())


def test_rich_stage_gate_does_not_mix_criteria_across_unrelated_fixtures(tmp_path, monkeypatch):
    examples = tmp_path / "examples"
    workflows = examples / "workflows"
    records = examples / "run-records"
    workflows.mkdir(parents=True)
    records.mkdir()

    source_examples = scaffolder.EXAMPLES_DIR
    source_workflow = json.loads(
        (source_examples / "workflows" / "industry-analysis-rich-stage.sanitized.json").read_text()
    )
    source_record = json.loads(
        (source_examples / "run-records" / "industry-analysis-compiler.sanitized.json").read_text()
    )

    # A proves every criterion except unresolved direction.
    a = json.loads(json.dumps(source_workflow))
    a["workflow_id"] = "industry-a"
    a["data_nodes"][0]["redacted"] = True
    # B proves unresolved direction, but has no matching record or redacted node.
    # Aggregating A+B would falsely open.
    b = json.loads(json.dumps(source_workflow))
    b["workflow_id"] = "industry-b"
    b["edges"] = [{**b["edges"][0], "direction_status": "unresolved", "confidence": "unknown"}]

    (workflows / "a.json").write_text(json.dumps(a))
    (workflows / "b.json").write_text(json.dumps(b))
    (records / "a.json").write_text(json.dumps(source_record))
    monkeypatch.setattr(scaffolder, "EXAMPLES_DIR", examples)

    status = scaffolder.rich_stage_gate_status()
    assert status["open"] is False
    assert status["workflow_id"] == "industry-a"  # best candidate, still incomplete
    assert status["criteria"]["unresolved_edge"] is False


def test_rich_stage_gate_ignores_field_shaped_but_schema_invalid_fixtures(
    tmp_path, monkeypatch,
):
    examples = tmp_path / "examples"
    workflows = examples / "workflows"
    records = examples / "run-records"
    workflows.mkdir(parents=True)
    records.mkdir()
    (workflows / "invalid.json").write_text(json.dumps({
        "workflow_id": "industry-invalid",
        "declared_processes": [{"process_id": "stage:a", "role": "producer"}],
        "edges": [
            {"from": "stage:a", "to": "data-a", "direction_status": "confirmed"},
            {"from": "data-a", "to": "stage:a", "direction_status": "unresolved"},
        ],
        "data_nodes": [{"node_id": "data-a", "redacted": True}],
    }))
    (records / "invalid.json").write_text(json.dumps({
        "schema_version": "0.2", "process_id": "stage:a", "artifacts": [],
    }))
    monkeypatch.setattr(scaffolder, "EXAMPLES_DIR", examples)

    status = scaffolder.rich_stage_gate_status()
    assert status["open"] is False
    assert status["workflow_id"] is None
    assert not any(status["criteria"].values())


@pytest.mark.parametrize("mutation, expected_open, false_criterion", [
    ("fully-bound", True, None),
    ("unrelated-unresolved-edge", False, "unresolved_edge"),
    ("unprovenanced-confirmed-edge", False, "confirmed_edge"),
    ("unbound-redacted-node", False, "redaction_sensitive_artifact"),
])
def test_rich_stage_gate_binds_evidence_to_one_declared_stage_and_record(
    tmp_path, monkeypatch, mutation, expected_open, false_criterion,
):
    examples = tmp_path / "examples"
    workflows = examples / "workflows"
    records = examples / "run-records"
    workflows.mkdir(parents=True)
    records.mkdir()
    source_examples = scaffolder.EXAMPLES_DIR
    workflow = json.loads(
        (source_examples / "workflows" / "industry-analysis-rich-stage.sanitized.json").read_text()
    )
    record = json.loads(
        (source_examples / "run-records" / "industry-analysis-compiler.sanitized.json").read_text()
    )
    workflow["workflow_id"] = "industry-bound-gate"
    workflow["edges"].append({
        "from": "stage:industry-analysis-compiler",
        "to": "data-industry-watchlist",
        "provenance": "inferred",
        "confidence": "unknown",
        "direction_status": "unresolved",
    })
    analysis_node = next(
        node for node in workflow["data_nodes"]
        if node["path"] == record["artifacts"][0]["path"]
    )
    analysis_node["redacted"] = True

    if mutation == "unrelated-unresolved-edge":
        workflow["edges"][-1]["from"] = "data-industry-note"
    elif mutation == "unprovenanced-confirmed-edge":
        for edge in workflow["edges"]:
            if edge["direction_status"] == "confirmed":
                edge.pop("provenance", None)
    elif mutation == "unbound-redacted-node":
        analysis_node["redacted"] = False
        next(
            node for node in workflow["data_nodes"]
            if node["node_id"] == "data-industry-watchlist"
        )["redacted"] = True

    (workflows / "bound.json").write_text(json.dumps(workflow))
    (records / "bound.json").write_text(json.dumps(record))
    monkeypatch.setattr(scaffolder, "EXAMPLES_DIR", examples)

    status = scaffolder.rich_stage_gate_status()
    assert status["open"] is expected_open
    if false_criterion is not None:
        assert status["criteria"][false_criterion] is False


def test_scaffold_cli_dry_run_json_is_deterministic_and_read_only(
    tmp_path, fixture_profile, fixture_sessions, capsys,
):
    out = tmp_path / "store"
    argv = [
        "--profile", str(fixture_profile),
        "--sessions-dir", str(fixture_sessions),
        "--out", str(out),
        "scaffold", "--workflow-id", "cli-wf",
        "--crons", "scout001,analysis001", "--dry-run", "--json",
    ]
    assert main(argv) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["contract_version"] == 1
    assert first["command"] == "scaffold"
    assert first["mode"] == "dry-run"
    assert first["ok"] is True
    assert first["status"] == "ready"
    assert first["written"] is False
    assert first["definition"]["process_ids"] == ["analysis001", "scout001"]
    assert not (out / "workflows" / "cli-wf.json").exists()

    assert main(argv) == 0
    second = json.loads(capsys.readouterr().out)
    assert second == first


def test_scaffold_cli_next_command_preserves_selectors_and_confirmed_digest(
    tmp_path, fixture_profile, capsys,
):
    out = tmp_path / "store with spaces"
    workflows = out / "workflows"
    workflows.mkdir(parents=True)
    target = workflows / "protected.json"
    target.write_text(_canonical({
        "workflow_id": "protected", "name": "Protected", "status": "confirmed",
        "source_system": "hermes_cron", "process_ids": ["scout001"],
        "data_nodes": [], "edges": [],
    }))

    assert main([
        "scaffold", "--profile", str(fixture_profile), "--out", str(out),
        "--workflow-id", "protected", "--crons", "scout001,analysis001",
        "--script", "analysis.py", "--skill", "industry-analysis-skill",
        "--state-root", "state/operator-selected.json", "--dry-run", "--json",
    ]) == 0
    envelope = json.loads(capsys.readouterr().out)
    command = envelope["next_command"]
    assert "--script analysis.py" in command
    assert "--skill industry-analysis-skill" in command
    assert "--state-root state/operator-selected.json" in command
    assert f"--expect-digest {envelope['precondition_digest']}" in command
    assert "'" + str(out) + "'" in command  # shell-safe path with spaces


def test_scaffold_cli_output_store_file_returns_structured_operational_error(
    tmp_path, fixture_profile, capsys,
):
    out = tmp_path / "not-a-directory"
    out.write_text("occupied")

    rc = main([
        "scaffold", "--profile", str(fixture_profile), "--out", str(out),
        "--workflow-id", "io-envelope", "--crons", "scout001",
        "--apply", "--json",
    ])
    captured = capsys.readouterr()
    envelope = json.loads(captured.out)

    assert rc == 1
    assert envelope["status"] == "error"
    assert envelope["diagnostics"][0]["code"] == "AFH-APPLY-004"
    assert "Traceback" not in captured.err
    assert out.read_text() == "occupied"


def test_scaffold_cli_human_mode_surfaces_unresolved_warning(
    tmp_path, fixture_profile, capsys,
):
    assert main([
        "scaffold", "--profile", str(fixture_profile), "--out", str(tmp_path / "out"),
        "--workflow-id", "warn", "--crons", "scout001,ghost999", "--dry-run",
    ]) == 0
    captured = capsys.readouterr()
    assert "AFH-SCAFFOLD-UNRESOLVED-CRON" in captured.err
    assert "ghost999" in captured.err


def test_scaffold_cli_apply_new_definition_and_emit_human_path(
    tmp_path, fixture_profile, capsys,
):
    out = tmp_path / "store"
    assert main([
        "scaffold", "--profile", str(fixture_profile), "--out", str(out),
        "--workflow-id", "fresh-cli", "--crons", "scout001,analysis001",
        "--apply",
    ]) == 0
    captured = capsys.readouterr()
    assert "written:" in captured.out
    assert str(out / "workflows" / "fresh-cli.json") in captured.out
    assert (out / "workflows" / "fresh-cli.json").exists()


def test_scaffold_cli_rich_stage_apply_is_blocked_with_zero_write(
    tmp_path, fixture_profile, capsys,
):
    out = tmp_path / "store"
    assert main([
        "scaffold", "--profile", str(fixture_profile), "--out", str(out),
        "--workflow-id", "rich-blocked", "--crons", "scout001,analysis001",
        "--script", "analysis.py", "--apply", "--json",
    ]) == 3
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["status"] == "blocked"
    assert envelope["written"] is False
    assert envelope["diagnostics"][0]["code"] == "AFH-SCAFFOLD-RICH-GATED"
    assert not (out / "workflows" / "rich-blocked.json").exists()


def test_scaffold_cli_confirmed_overwrite_returns_three_and_no_write(
    tmp_path, fixture_profile, capsys,
):
    out = tmp_path / "store"
    workflows = out / "workflows"
    workflows.mkdir(parents=True)
    target = workflows / "protected.json"
    original = {
        "workflow_id": "protected", "name": "Protected", "status": "confirmed",
        "source_system": "hermes_cron", "process_ids": ["scout001"],
        "data_nodes": [], "edges": [],
    }
    target.write_text(_canonical(original))
    before = target.read_bytes()

    assert main([
        "scaffold", "--profile", str(fixture_profile), "--out", str(out),
        "--workflow-id", "protected", "--crons", "scout001,analysis001",
        "--apply", "--json",
    ]) == 3
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["ok"] is False
    assert envelope["status"] == "blocked"
    assert envelope["written"] is False
    assert envelope["diagnostics"][0]["code"] == "AFH-APPLY-001"
    assert target.read_bytes() == before


def test_scaffold_cli_requires_exactly_one_mode(capsys):
    assert main([
        "scaffold", "--workflow-id", "wf", "--crons", "scout001",
    ]) == 2
    assert "--dry-run" in capsys.readouterr().err
