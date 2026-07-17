"""Read E1-conforming run records from the profile drop directory.

Producers write ~/.hermes/profiles/<p>/run-records/<process-id>/<run-id>.json
(schema/run-record.schema.json). The scanner only reads. Non-conforming or
future-versioned records degrade gracefully and surface as findings.
"""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema

from .. import RUN_RECORD_SCHEMA_VERSION
from ..config import load_schema
from ..redaction import redact_text

_validator: jsonschema.Validator | None = None


def _get_validator():
    global _validator
    if _validator is None:
        _validator = jsonschema.Draft202012Validator(load_schema("run-record.schema.json"))
    return _validator


def parse_run_record(path: Path) -> dict:
    process_id = path.parent.name
    fallback = {
        "run_id": f"record-{path.stem}",
        "process_id": process_id,
        "started_at": None,
        "ended_at": None,
        "status": "unknown",
        "error": None,
        "evidence": {"source": "run_record", "path": str(path), "legacy": False},
        "trace": None,
        "io": {"inputs": [], "outputs": []},
        "_invalid": None,
    }
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        fallback["_invalid"] = f"unreadable run record: {e.__class__.__name__}"
        return fallback
    if not isinstance(data, dict):
        fallback["_invalid"] = "non-conforming record: run record must be a JSON object"
        return fallback
    if data.get("schema_version") not in {"0.1", RUN_RECORD_SCHEMA_VERSION}:
        fallback["_invalid"] = f"record schema v{data.get('schema_version')} unsupported"
        return fallback
    errors = sorted(_get_validator().iter_errors(data), key=lambda e: e.json_path)
    if errors:
        fallback["_invalid"] = f"non-conforming record: {errors[0].message[:200]}"
        return fallback
    if data.get("process_id") != process_id:
        fallback["_invalid"] = "non-conforming record: process_id does not match its run-record directory"
        return fallback
    application_key = data.get("application_key")
    correlation = data.get("correlation") if isinstance(data.get("correlation"), dict) else None
    if application_key is not None and correlation is not None:
        correlated_application_key = correlation.get("application_key")
        if correlated_application_key is not None and correlated_application_key != application_key:
            fallback["_invalid"] = "non-conforming record: correlation application_key does not match application_key"
            return fallback

    # v0.2 is metadata-only. Legacy trace/error/io parsing is intentionally
    # confined to v0.1 for backward compatibility.
    legacy_data = data if data.get("schema_version") == "0.1" else {}
    steps = []
    failing = None
    for i, s in enumerate(legacy_data.get("steps") or []):
        status = s.get("status", "unknown")
        if status == "error":
            failing = i
        raw_detail = (s.get("detail") or "")[:300]
        detail, n_red = redact_text(raw_detail)
        steps.append({
            "index": i,
            "kind": "script",
            "name": s.get("name", f"step {i + 1}"),
            "status": status,
            "duration_s": s.get("duration_s"),
            "detail": detail or None,
            "redacted": n_red > 0,
        })
    err = legacy_data.get("error")
    error = None
    if err and isinstance(err, dict):
        message, _ = redact_text(err.get("message", "run failed")[:500])
        error = {"message": message, "failing_step_index": failing}
    if correlation is not None:
        correlation = {str(k): str(v) for k, v in correlation.items() if isinstance(v, str)}
    artifacts = []
    for artifact in data.get("artifacts") or []:
        if not isinstance(artifact, dict):
            continue
        artifacts.append({
            "kind": artifact.get("kind"),
            "path": artifact.get("path"),
            "sha256": artifact.get("sha256"),
            "schema_version": artifact.get("schema_version"),
        })
    return {
        "run_id": data["run_id"],
        "process_id": data.get("process_id", process_id),
        "started_at": data.get("started_at"),
        "ended_at": data.get("ended_at"),
        "status": data.get("status", "unknown"),
        "application_key": data.get("application_key"),
        "correlation": correlation,
        "phase": data.get("phase"),
        "artifacts": artifacts,
        "error": error,
        "evidence": {"source": "run_record", "path": str(path), "legacy": False},
        "trace": {
            "steps": steps,
            "failing_step_index": failing,
            "badges": [],
            "message_count": None,
            "model": legacy_data.get("model"),
        } if steps else None,
        "io": {
            "inputs": [{"path": p, "exists": None, "redacted": False} for p in legacy_data.get("inputs") or []],
            "outputs": [{"path": p, "exists": None, "redacted": False} for p in legacy_data.get("outputs") or []],
        },
        "_invalid": None,
    }


def read_run_records(run_records_dir: Path, process_id: str, cache) -> tuple[list[dict], list[str]]:
    """Return (valid runs, invalid-record messages)."""
    rec_dir = run_records_dir / process_id
    if not rec_dir.is_dir():
        return [], []
    runs: list[dict] = []
    invalid = [
        f"{partial.name}: partial run-record temp file ignored"
        for partial in sorted(rec_dir.iterdir())
        if partial.is_file() and partial.name.endswith(".tmp")
    ]
    for rec in sorted(rec_dir.glob("*.json")):
        parsed = cache.get_or_derive(rec, parse_run_record)
        if parsed.get("_invalid"):
            invalid.append(f"{rec.name}: {parsed['_invalid']}")
        else:
            parsed = {k: v for k, v in parsed.items() if k != "_invalid"}
            runs.append(parsed)
    return runs, invalid
