from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema

from . import DEFINITION_SCHEMA_VERSION
from .config import DEFAULT_PROFILE, load_schema
from .cron_scanner import load_jobs

DIAGNOSTIC_CODE_DEFINITION_INVALID = "AFH-DEF-001"
_WORKFLOW_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_STAGE_ID_RE = re.compile(r"^stage:[A-Za-z0-9][A-Za-z0-9_.-]{0,121}$")


@dataclass(frozen=True)
class DefinitionLoadResult:
    valid: list[dict[str, Any]]
    invalid: list[dict[str, Any]]


def _validator() -> jsonschema.Draft202012Validator:
    return jsonschema.Draft202012Validator(load_schema("workflow-definition.schema.json"))


def _pointer(error: jsonschema.ValidationError | None) -> str:
    if error is None or not list(error.absolute_path):
        return "/"
    return "/" + "/".join(str(p).replace("~", "~0").replace("/", "~1") for p in error.absolute_path)


def _expected(error: jsonschema.ValidationError | None) -> str:
    if error is None:
        return "strict JSON matching workflow-definition.schema.json"
    if error.validator == "enum":
        return "one of " + ", ".join(repr(v) for v in error.validator_value)
    if error.validator == "required":
        return "required properties " + ", ".join(str(v) for v in error.validator_value)
    if error.validator == "additionalProperties":
        return "no additional properties"
    if error.validator == "type":
        return f"type {error.validator_value!r}"
    if error.validator == "minLength":
        return f"minLength {error.validator_value}"
    if error.validator == "uniqueItems":
        return "unique items"
    return str(error.validator_value)


def _got(data: Any, error: jsonschema.ValidationError | None) -> Any:
    if error is None:
        return None
    if error.validator == "required":
        return "missing"
    if error.validator == "additionalProperties":
        return "additional property"
    instance = error.instance
    if isinstance(instance, (str, int, float, bool)) or instance is None:
        return instance
    if isinstance(instance, list):
        return f"array[{len(instance)}]"
    if isinstance(instance, dict):
        return "object"
    return type(instance).__name__


def _with_pointer_alias(diagnostic: dict[str, Any], *, severity: str) -> dict[str, Any]:
    diagnostic.setdefault("pointer", diagnostic.get("json_pointer", "/"))
    diagnostic["json_pointer"] = diagnostic["pointer"]
    diagnostic["severity"] = severity
    return diagnostic


def _semantic_diagnostic(path: Path, pointer: str, message: str, *, expected: str, got: Any) -> dict[str, Any]:
    return _with_pointer_alias({
        "code": DIAGNOSTIC_CODE_DEFINITION_INVALID,
        "path": str(path),
        "pointer": pointer,
        "message": message,
        "expected": expected,
        "got": got,
        "next_action": "Edit the workflow definition JSON to use only declared process_ids, chat_process_id, and data node IDs, then run `agentflow-health validate-definition <path>`.",
    }, severity="error")


def diagnostic_for_error(path: Path, error: jsonschema.ValidationError | None, *, message: str | None = None) -> dict[str, Any]:
    pointer = _pointer(error)
    return _with_pointer_alias({
        "code": DIAGNOSTIC_CODE_DEFINITION_INVALID,
        "path": str(path),
        "pointer": pointer,
        "message": message or (error.message if error is not None else "workflow definition is invalid"),
        "expected": _expected(error),
        "got": _got(None, error),
        "next_action": "Edit the workflow definition JSON to match schema/workflow-definition.schema.json, then run `agentflow-health validate-definition <path>`.",
    }, severity="error")


def finding_from_diagnostic(workflow_id: str, diagnostic: dict[str, Any]) -> dict[str, Any]:
    return {
        "finding_id": f"{workflow_id}-definition-invalid",
        "type": "definition_invalid",
        "severity": "critical",
        "message": diagnostic["message"],
        "path": diagnostic["path"],
        "process_id": None,
        "code": diagnostic["code"],
        "pointer": diagnostic["pointer"],
        "expected": diagnostic["expected"],
        "got": None if diagnostic.get("got") is None else str(diagnostic.get("got")),
        "next_action": diagnostic["next_action"],
    }


def _safe_string(value: Any, default: str) -> str:
    return value if isinstance(value, str) and value else default


def _safe_workflow_id(value: Any, default: str) -> str:
    return value if isinstance(value, str) and _WORKFLOW_ID_RE.fullmatch(value) else default


def _safe_nullable_string(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _safe_process_ids(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str) and v] if isinstance(value, list) else []


def _safe_status(value: Any) -> str:
    return value if value in ("confirmed", "proposed") else "confirmed"


def _safe_source(value: Any) -> str:
    return value if value in ("hermes_cron", "hermes_chat", "manual") else "manual"


def _invalid_shell(path: Path, data: dict[str, Any] | None, diagnostic: dict[str, Any]) -> dict[str, Any]:
    stem = "".join(c if c.isalnum() or c in "-_" else "-" for c in path.stem).strip("-") or "definition"
    workflow_id = _safe_workflow_id((data or {}).get("workflow_id"), f"invalid-definition-{stem}")
    shell = {
        "workflow_id": workflow_id,
        "name": _safe_string((data or {}).get("name"), f"Invalid definition: {path.name}"),
        "summary": _safe_nullable_string((data or {}).get("summary")) or "Workflow definition is invalid; fix diagnostics before relying on it.",
        "status": _safe_status((data or {}).get("status")),
        "source_system": _safe_source((data or {}).get("source_system")),
        "owner": _safe_nullable_string((data or {}).get("owner")),
        "primary_skill": _safe_nullable_string((data or {}).get("primary_skill")),
        "chat_process_id": _safe_nullable_string((data or {}).get("chat_process_id")),
        "detached_sessions": [],
        "process_ids": _safe_process_ids((data or {}).get("process_ids")),
        "anchor_process_id": _safe_nullable_string((data or {}).get("anchor_process_id")),
        "data_nodes": [],
        "edges": [],
        "proposed_reason": [],
        "_definition_invalid": True,
    }
    shell["_definition_findings"] = [finding_from_diagnostic(workflow_id, diagnostic)]
    return shell


def _semantic_diagnostics(data: dict[str, Any], path: Path) -> list[dict[str, Any]]:
    diagnostics: list[dict[str, Any]] = []
    process_ids = [v for v in data.get("process_ids", []) if isinstance(v, str)]
    cron_ids = set(process_ids)
    data_node_ids: list[str] = []
    seen_nodes: set[str] = set()
    for i, node in enumerate(data.get("data_nodes", []) if isinstance(data.get("data_nodes"), list) else []):
        if not isinstance(node, dict):
            continue
        node_id = node.get("node_id")
        if not isinstance(node_id, str) or not node_id:
            continue
        if node_id in seen_nodes:
            diagnostics.append(_semantic_diagnostic(
                path, f"/data_nodes/{i}/node_id", f"duplicate data node id '{node_id}'",
                expected="unique data_nodes[].node_id values", got=node_id,
            ))
        seen_nodes.add(node_id)
        data_node_ids.append(node_id)

    chat_process_id = data.get("chat_process_id") if isinstance(data.get("chat_process_id"), str) and data.get("chat_process_id") else None
    declared_ids: set[str] = set()
    declared_roles: dict[str, str] = {}
    for i, stage in enumerate(data.get("declared_processes", []) if isinstance(data.get("declared_processes"), list) else []):
        if not isinstance(stage, dict):
            continue
        pid = stage.get("process_id")
        role = stage.get("role")
        if not isinstance(pid, str) or not pid:
            continue
        if not _STAGE_ID_RE.fullmatch(pid):
            diagnostics.append(_semantic_diagnostic(
                path, f"/declared_processes/{i}/process_id", f"declared process_id '{pid}' is not a stable stage: id",
                expected="filename-safe id matching stage:<A-Za-z0-9_.->", got=pid,
            ))
        if pid in declared_ids:
            diagnostics.append(_semantic_diagnostic(
                path, f"/declared_processes/{i}/process_id", f"duplicate declared stage id '{pid}'",
                expected="unique declared_processes[].process_id values", got=pid,
            ))
        if pid in cron_ids:
            diagnostics.append(_semantic_diagnostic(
                path, f"/declared_processes/{i}/process_id", f"declared stage id '{pid}' collides with a cron process_id",
                expected="declared stage id not present in process_ids", got=pid,
            ))
        if chat_process_id and pid == chat_process_id:
            diagnostics.append(_semantic_diagnostic(
                path, f"/declared_processes/{i}/process_id", f"declared stage id '{pid}' collides with chat_process_id",
                expected="declared stage id distinct from chat_process_id", got=pid,
            ))
        if pid in set(data_node_ids):
            diagnostics.append(_semantic_diagnostic(
                path, f"/data_nodes/{data_node_ids.index(pid)}/node_id", f"data node id '{pid}' collides with a declared stage id",
                expected="data_nodes[].node_id distinct from declared stage ids", got=pid,
            ))
        declared_ids.add(pid)
        if isinstance(role, str):
            declared_roles[pid] = role

    allowed = set(process_ids) | set(data_node_ids) | declared_ids
    if chat_process_id:
        allowed.add(chat_process_id)

    anchor = data.get("anchor_process_id")
    if isinstance(anchor, str) and anchor:
        if anchor in declared_roles and declared_roles[anchor] == "monitor":
            diagnostics.append(_semantic_diagnostic(
                path, "/anchor_process_id", "monitor declared stages cannot be workflow anchors",
                expected="a cron process_id, chat_process_id, or non-monitor declared stage id", got=anchor,
            ))
        elif anchor not in set(process_ids) and anchor != chat_process_id and anchor not in declared_ids:
            diagnostics.append(_semantic_diagnostic(
                path, "/anchor_process_id", "anchor_process_id must reference a declared process_id, chat_process_id, or declared stage id",
                expected="one of process_ids, chat_process_id, or non-monitor declared_processes[].process_id", got=anchor,
            ))

    for i, edge in enumerate(data.get("edges", []) if isinstance(data.get("edges"), list) else []):
        if not isinstance(edge, dict):
            continue
        for key in ("from", "to"):
            endpoint = edge.get(key)
            if isinstance(endpoint, str) and endpoint not in allowed:
                diagnostics.append(_semantic_diagnostic(
                    path, f"/edges/{i}/{key}", f"edge {key} endpoint '{endpoint}' is not declared",
                    expected="one of process_ids, declared_processes[].process_id, chat_process_id, or data_nodes[].node_id", got=endpoint,
                ))
    return diagnostics


def validate_definition_data(data: Any, path: Path) -> dict[str, Any]:
    if not isinstance(data, dict):
        diag = _with_pointer_alias({
            "code": DIAGNOSTIC_CODE_DEFINITION_INVALID,
            "path": str(path),
            "pointer": "/",
            "message": "workflow definition must be a JSON object",
            "expected": "object",
            "got": type(data).__name__,
            "next_action": "Edit the workflow definition JSON to match schema/workflow-definition.schema.json, then run `agentflow-health validate-definition <path>`.",
        }, severity="error")
        return {"ok": False, "definition_schema_version": DEFINITION_SCHEMA_VERSION, "path": str(path), "diagnostics": [diag]}
    errors = sorted(_validator().iter_errors(data), key=lambda e: e.json_path)
    diagnostics = [diagnostic_for_error(path, e) for e in errors]
    diagnostics.extend(_semantic_diagnostics(data, path))
    return {
        "ok": not diagnostics,
        "definition_schema_version": DEFINITION_SCHEMA_VERSION,
        "path": str(path),
        "diagnostics": diagnostics,
    }


def _warning(path: Path, pointer: str, code: str, message: str, *, expected: str, got: Any, next_action: str) -> dict[str, Any]:
    return _with_pointer_alias({
        "code": code,
        "path": str(path),
        "pointer": pointer,
        "message": message,
        "expected": expected,
        "got": got,
        "next_action": next_action,
    }, severity="warning")


def _cron_reference_warnings(data: dict[str, Any], path: Path, profile: Path, explicit_profile: bool) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    jobs_file = profile / "cron" / "jobs.json"
    jobs, findings = load_jobs(jobs_file)
    if findings:
        if explicit_profile:
            diagnostics = [
                _with_pointer_alias({
                    "code": "AFH-JOBS-001",
                    "path": str(jobs_file),
                    "pointer": "/process_ids",
                    "message": f"selected profile jobs.json is inaccessible: {findings[0]['message']}",
                    "expected": "readable selected profile cron/jobs.json for cron id resolution",
                    "got": findings[0].get("type"),
                    "next_action": "Fix --profile or its cron/jobs.json, or omit --profile to validate only schema/internal references.",
                }, severity="error")
            ]
            return [], diagnostics
        return [], []
    known = {j.get("id") for j in jobs if isinstance(j.get("id"), str)}
    warnings: list[dict[str, Any]] = []
    for i, pid in enumerate(data.get("process_ids", []) if isinstance(data.get("process_ids"), list) else []):
        if isinstance(pid, str) and pid not in known:
            warnings.append(_warning(
                path, f"/process_ids/{i}", "AFH-DEF-UNRESOLVED-CRON",
                f"process_id '{pid}' is not present in selected cron jobs.json",
                expected="cron job id present in selected profile cron/jobs.json",
                got=pid,
                next_action="Confirm the id is intentionally unresolved, fix --profile, or update the workflow definition process_ids.",
            ))
    return warnings, []


def validate_definition_file(path: Path, diff_against: Path | None = None, *,
                             profile: Path | None = None, explicit_profile: bool = False) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        diag = _with_pointer_alias({
            "code": DIAGNOSTIC_CODE_DEFINITION_INVALID,
            "path": str(path),
            "pointer": "/",
            "message": f"workflow definition is malformed JSON: {e.msg} at line {e.lineno}, column {e.colno}",
            "expected": "strict JSON",
            "got": "malformed JSON",
            "next_action": "Remove comments/trailing commas or repair JSON syntax, then run `agentflow-health validate-definition <path>`.",
        }, severity="error")
        return {"ok": False, "definition_schema_version": DEFINITION_SCHEMA_VERSION, "path": str(path), "diagnostics": [diag], "warnings": []}
    except OSError as e:
        diag = _with_pointer_alias({
            "code": DIAGNOSTIC_CODE_DEFINITION_INVALID,
            "path": str(path),
            "pointer": "/",
            "message": f"workflow definition is unreadable: {e}",
            "expected": "readable JSON file",
            "got": "unreadable file",
            "next_action": "Check the path and file permissions, then run `agentflow-health validate-definition <path>`.",
        }, severity="error")
        return {"ok": False, "definition_schema_version": DEFINITION_SCHEMA_VERSION, "path": str(path), "diagnostics": [diag], "warnings": []}

    envelope = validate_definition_data(data, path)
    warnings: list[dict[str, Any]] = []
    if isinstance(data, dict) and envelope["ok"]:
        cron_warnings, cron_diagnostics = _cron_reference_warnings(data, path, profile or DEFAULT_PROFILE, explicit_profile)
        warnings.extend(cron_warnings)
        if cron_diagnostics:
            envelope["diagnostics"].extend(cron_diagnostics)
            envelope["ok"] = False
    envelope["diff"] = None
    if diff_against is not None:
        try:
            other = json.loads(diff_against.read_text())
            before = json.dumps(other, indent=2, sort_keys=True).splitlines()
            after = json.dumps(data, indent=2, sort_keys=True).splitlines()
            envelope["diff"] = "\n".join(difflib.unified_diff(
                before,
                after,
                fromfile=str(diff_against),
                tofile=str(path),
                lineterm="",
            ))
            if other != data:
                warnings.append(_warning(
                    path, "/", "AFH-DEF-DIFF-001", f"definition differs from {diff_against}",
                    expected="matching canonical JSON",
                    got="different JSON value",
                    next_action="Review the included deterministic unified diff before confirming this file.",
                ))
        except (OSError, json.JSONDecodeError) as e:
            warnings.append(_warning(
                diff_against, "/", "AFH-DEF-DIFF-001", f"diff-against file could not be read as JSON: {e}",
                expected="readable JSON file",
                got=e.__class__.__name__,
                next_action="Fix --diff-against or omit it.",
            ))
    envelope["warnings"] = warnings
    return envelope


def load_definitions(workflows_dir: Path) -> DefinitionLoadResult:
    if not workflows_dir.is_dir():
        return DefinitionLoadResult(valid=[], invalid=[])
    valid: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    for f in sorted(workflows_dir.glob("*.json")):
        try:
            data = json.loads(f.read_text())
        except json.JSONDecodeError as e:
            diag = _with_pointer_alias({
                "code": DIAGNOSTIC_CODE_DEFINITION_INVALID,
                "path": str(f),
                "pointer": "/",
                "message": f"workflow definition is malformed JSON: {e.msg} at line {e.lineno}, column {e.colno}",
                "expected": "strict JSON",
                "got": "malformed JSON",
                "next_action": "Remove comments/trailing commas or repair JSON syntax, then run `agentflow-health validate-definition <path>`.",
            }, severity="error")
            invalid.append(diag)
            valid.append(_invalid_shell(f, None, diag))
            continue
        except OSError as e:
            diag = _with_pointer_alias({
                "code": DIAGNOSTIC_CODE_DEFINITION_INVALID,
                "path": str(f),
                "pointer": "/",
                "message": f"workflow definition is unreadable: {e}",
                "expected": "readable JSON file",
                "got": "unreadable file",
                "next_action": "Check the path and file permissions, then run `agentflow-health validate-definition <path>`.",
            }, severity="error")
            invalid.append(diag)
            valid.append(_invalid_shell(f, None, diag))
            continue
        envelope = validate_definition_data(data, f)
        if envelope["ok"]:
            valid.append(data)
        else:
            diag = envelope["diagnostics"][0]
            invalid.append(diag)
            valid.append(_invalid_shell(f, data if isinstance(data, dict) else None, diag))
    return DefinitionLoadResult(valid=valid, invalid=invalid)
