from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _diagnostic(kind: str, severity: str, message: str, field: str, path: str | None) -> dict[str, Any]:
    identity = "\u0000".join((field, path or "", message)).encode()
    suffix = hashlib.sha256(identity).hexdigest()[:8]
    return {
        "finding_id": f"timestamp-{kind}-{suffix}",
        "type": kind,
        "severity": severity,
        "message": message,
        "path": path,
        "process_id": None,
        "code": "AFH-TIME-001" if kind == "invalid_timestamp" else "AFH-TIME-LEGACY-001",
        "pointer": f"/{field}" if field else "/",
        "expected": "ISO-8601 timestamp with timezone",
        "got": "naive timestamp" if kind == "legacy_naive_timestamp" else "invalid timestamp",
        "next_action": "Write timezone-aware ISO timestamps; legacy naive timestamps are interpreted in the host local timezone before UTC normalization.",
    }


def normalize_iso_to_utc(value: Any, *, field: str = "timestamp", path: str | Path | None = None) -> tuple[str | None, dict[str, Any] | None]:
    if value in (None, ""):
        return None, None
    if not isinstance(value, str):
        return None, _diagnostic("invalid_timestamp", "warning", f"{field} is not a string timestamp", field, str(path) if path else None)
    raw = value.strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None, _diagnostic("invalid_timestamp", "warning", f"{field} is not a valid ISO timestamp: {raw}", field, str(path) if path else None)
    if parsed.tzinfo is None:
        local = parsed.astimezone()
        return local.astimezone(timezone.utc).isoformat(timespec="seconds"), _diagnostic(
            "legacy_naive_timestamp",
            "info",
            f"{field} was timezone-naive and was interpreted as host local time before UTC normalization",
            field,
            str(path) if path else None,
        )
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds"), None


def latest_iso_utc(runs: list[dict[str, Any]]) -> str | None:
    valid: list[str] = []
    for run in runs:
        normalized, _ = normalize_iso_to_utc(run.get("started_at"), field="started_at", path=(run.get("evidence") or {}).get("path"))
        if normalized:
            valid.append(normalized)
    return max(valid) if valid else None
