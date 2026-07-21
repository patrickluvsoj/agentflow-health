import json

import jsonschema

from agentflow_health.config import load_schema
from agentflow_health.definition_loader import load_definitions, validate_definition_file


def _valid_definition(**overrides):
    base = {
        "workflow_id": "wf-one",
        "name": "Workflow One",
        "summary": "A test workflow",
        "status": "confirmed",
        "source_system": "hermes_cron",
        "owner": "ops",
        "primary_skill": None,
        "chat_process_id": None,
        "detached_sessions": [],
        "process_ids": ["p1", "p2"],
        "anchor_process_id": "p2",
        "data_nodes": [
            {
                "node_id": "data-1",
                "label": "external ticket",
                "kind": "external",
                "path": None,
                "path_pattern": None,
                "external_ref": {"system": "linear", "id": "AFH-1", "url": "https://example.invalid/AFH-1"},
                "state": "unknown",
                "redacted": False,
            }
        ],
        "edges": [{"from": "p1", "to": "data-1"}, {"from": "data-1", "to": "p2"}],
        "proposed_reason": [],
    }
    base.update(overrides)
    return base


def test_workflow_definition_schema_is_strict_at_owned_objects():
    schema = load_schema("workflow-definition.schema.json")
    validator = jsonschema.Draft202012Validator(schema)
    assert list(validator.iter_errors(_valid_definition())) == []

    top_extra = _valid_definition(extra=True)
    assert any("Additional properties" in e.message for e in validator.iter_errors(top_extra))

    nested_extra = _valid_definition()
    nested_extra["data_nodes"][0]["external_ref"]["secret"] = "not allowed"
    assert any("Additional properties" in e.message for e in validator.iter_errors(nested_extra))


def test_workflow_definition_schema_accepts_legacy_url_or_id_and_new_identifiers():
    schema = load_schema("workflow-definition.schema.json")
    validator = jsonschema.Draft202012Validator(schema)

    legacy = _valid_definition()
    legacy["data_nodes"][0]["external_ref"] = {"system": "linkedin", "url_or_id": "job-tracker"}
    assert list(validator.iter_errors(legacy)) == []

    by_url = _valid_definition()
    by_url["data_nodes"][0]["external_ref"] = {"system": "knowledge-os", "url": "https://example.invalid/kos"}
    assert list(validator.iter_errors(by_url)) == []

    missing_identifier = _valid_definition()
    missing_identifier["data_nodes"][0]["external_ref"] = {"system": "linkedin"}
    assert any(e.validator in {"anyOf", "oneOf"} for e in validator.iter_errors(missing_identifier))


def test_load_definitions_returns_shells_and_diagnostics_without_printing(tmp_path, capsys):
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    (workflows / "good.json").write_text(json.dumps(_valid_definition(workflow_id="good")))
    bad = _valid_definition(workflow_id="bad-confirmed", status="confirmed")
    bad["unexpected"] = True
    (workflows / "bad.json").write_text(json.dumps(bad))
    (workflows / "broken.json").write_text('{"workflow_id": "broken",')

    result = load_definitions(workflows)

    assert capsys.readouterr().err == ""
    ids = [d["workflow_id"] for d in result.valid]
    assert ids == ["bad-confirmed", "invalid-definition-broken", "good"]
    shell = next(d for d in result.valid if d["workflow_id"] == "bad-confirmed")
    assert shell["status"] == "confirmed"
    assert shell["process_ids"] == ["p1", "p2"]
    assert shell["_definition_findings"][0]["type"] == "definition_invalid"
    assert shell["_definition_findings"][0]["code"] == "AFH-DEF-001"
    assert shell["_definition_findings"][0]["pointer"] == "/"
    malformed = next(d for d in result.valid if d["workflow_id"] == "invalid-definition-broken")
    assert malformed["_definition_findings"][0]["code"] == "AFH-DEF-001"
    assert len(result.invalid) == 2


def test_validate_definition_file_envelope_contains_shared_diagnostic_fields(tmp_path):
    path = tmp_path / "bad.json"
    bad = _valid_definition()
    bad["data_nodes"][0]["kind"] = "not-a-kind"
    path.write_text(json.dumps(bad))

    envelope = validate_definition_file(path)

    assert envelope["ok"] is False
    diag = envelope["diagnostics"][0]
    assert diag["code"] == "AFH-DEF-001"
    assert diag["path"] == str(path)
    assert diag["pointer"] == "/data_nodes/0/kind"
    assert diag["expected"]
    assert diag["got"] == "not-a-kind"
    assert diag["severity"] == "error"
    assert diag["json_pointer"] == "/data_nodes/0/kind"
    assert diag["next_action"].startswith("Edit the workflow definition")


def test_validate_definition_file_semantic_internal_refs_are_errors(tmp_path):
    path = tmp_path / "bad-refs.json"
    bad = _valid_definition(
        process_ids=["p1", "p1"],
        anchor_process_id="not-a-member",
        edges=[{"from": "p1", "to": "missing-node"}],
    )
    path.write_text(json.dumps(bad))

    envelope = validate_definition_file(path)

    assert envelope["ok"] is False
    assert {d["code"] for d in envelope["diagnostics"]} == {"AFH-DEF-001"}
    assert {d["severity"] for d in envelope["diagnostics"]} == {"error"}
    assert any(d["json_pointer"] == "/process_ids" for d in envelope["diagnostics"])
    assert any(d["json_pointer"] == "/anchor_process_id" for d in envelope["diagnostics"])
    assert any(d["json_pointer"] == "/edges/0/to" for d in envelope["diagnostics"])


def test_validate_definition_file_warns_for_cron_ids_absent_from_jobs(tmp_path, fixture_profile):
    path = tmp_path / "unknown-cron.json"
    definition = _valid_definition(
        process_ids=["scout001", "missing-cron"],
        anchor_process_id="scout001",
        edges=[],
    )
    path.write_text(json.dumps(definition))

    envelope = validate_definition_file(path, profile=fixture_profile, explicit_profile=True)

    assert envelope["ok"] is True
    assert envelope["warnings"][0]["code"] == "AFH-DEF-UNRESOLVED-CRON"
    assert envelope["warnings"][0]["severity"] == "warning"
    assert envelope["warnings"][0]["json_pointer"] == "/process_ids/1"


def test_workflow_id_rejects_path_traversal_and_invalid_shell_uses_safe_filename_id(tmp_path):
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    path = workflows / "evil.json"
    evil = _valid_definition(workflow_id="../../../pwned")
    path.write_text(json.dumps(evil))

    envelope = validate_definition_file(path)
    assert envelope["ok"] is False
    assert envelope["diagnostics"][0]["json_pointer"] == "/workflow_id"

    result = load_definitions(workflows)
    assert result.valid[0]["workflow_id"] == "invalid-definition-evil"
    assert "/" not in result.valid[0]["workflow_id"]


def test_diff_against_returns_deterministic_unified_diff(tmp_path):
    current = tmp_path / "current.json"
    baseline = tmp_path / "baseline.json"
    current.write_text(json.dumps(_valid_definition(name="Current")))
    baseline.write_text(json.dumps(_valid_definition(name="Baseline")))

    envelope = validate_definition_file(current, baseline)
    assert envelope["ok"] is True
    assert next(warning for warning in envelope["warnings"] if warning["code"] == "AFH-DEF-DIFF-001")
    assert envelope["diff"].startswith(f"--- {baseline}\n+++ {current}")
    assert '-  "name": "Baseline"' in envelope["diff"]
    assert '+  "name": "Current"' in envelope["diff"]
