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
    if data.get("schema_version") != RUN_RECORD_SCHEMA_VERSION:
        fallback["_invalid"] = f"record schema v{data.get('schema_version')} unsupported"
        return fallback
    errors = sorted(_get_validator().iter_errors(data), key=lambda e: e.json_path)
    if errors:
        fallback["_invalid"] = f"non-conforming record: {errors[0].message[:200]}"
        return fallback

    steps = []
    failing = None
    for i, s in enumerate(data.get("steps") or []):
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
    err = data.get("error")
    error = None
    if err and isinstance(err, dict):
        message, _ = redact_text(err.get("message", "run failed")[:500])
        error = {"message": message, "failing_step_index": failing}
    return {
        "run_id": data["run_id"],
        "process_id": data.get("process_id", process_id),
        "started_at": data.get("started_at"),
        "ended_at": data.get("ended_at"),
        "status": data.get("status", "unknown"),
        "error": error,
        "evidence": {"source": "run_record", "path": str(path), "legacy": False},
        "trace": {
            "steps": steps,
            "failing_step_index": failing,
            "badges": [],
            "message_count": None,
            "model": data.get("model"),
        } if steps else None,
        "io": {
            "inputs": [{"path": p, "exists": None, "redacted": False} for p in data.get("inputs") or []],
            "outputs": [{"path": p, "exists": None, "redacted": False} for p in data.get("outputs") or []],
        },
        "_invalid": None,
    }


def read_run_records(run_records_dir: Path, process_id: str, cache) -> tuple[list[dict], list[str]]:
    """Return (valid runs, invalid-record messages)."""
    rec_dir = run_records_dir / process_id
    if not rec_dir.is_dir():
        return [], []
    runs, invalid = [], []
    for rec in sorted(rec_dir.glob("*.json")):
        parsed = cache.get_or_derive(rec, parse_run_record)
        if parsed.get("_invalid"):
            invalid.append(f"{rec.name}: {parsed['_invalid']}")
        else:
            parsed = {k: v for k, v in parsed.items() if k != "_invalid"}
            runs.append(parsed)
    return runs, invalid
