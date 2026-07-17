"""Resolve DataNodes: existence/size/mtime for local paths; external refs stay unverified."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from .redaction import is_sensitive_path

STALE_AFTER_DAYS = 14


def resolve_data_node(node: dict) -> dict:
    """Fill state/size/mtime on a DataNode dict (from a WorkflowDefinition)."""
    out = dict(node)
    out.setdefault("redacted", False)
    if out.get("kind") == "external" or out.get("external_ref"):
        out["kind"] = "external"
        out.setdefault("state", "unverified")
        out["state"] = "unverified"
        return out
    raw = out.get("path")
    if not raw:
        out["state"] = "unknown"
        return out
    path = Path(raw).expanduser()
    # A definition author can mark a path sensitive even when the generic path
    # detector does not recognize it. Never downgrade that explicit decision.
    out["redacted"] = bool(out.get("redacted")) or is_sensitive_path(str(path))
    if not path.exists():
        out["state"] = "missing"
        out["size"] = None
        out["mtime"] = None
        return out
    try:
        stat = path.stat()
        out["size"] = stat.st_size if path.is_file() else None
        mtime = dt.datetime.fromtimestamp(stat.st_mtime).astimezone()
        out["mtime"] = mtime.isoformat(timespec="seconds")
        age_days = (dt.datetime.now().astimezone() - mtime).days
        out["state"] = "stale" if age_days > STALE_AFTER_DAYS else "exists"
    except OSError:
        out["state"] = "unknown"
    return out


def artifact_findings(workflow_id: str, nodes: list[dict]) -> list[dict]:
    findings = []
    for n in nodes:
        if n.get("state") == "missing":
            findings.append({
                "finding_id": f"{workflow_id}-artifact-missing-{n['node_id']}",
                "type": "missing_artifact",
                "severity": "warning",
                "message": f"{n['label']}: expected path missing",
                "path": n.get("path"),
                "process_id": None,
            })
        elif n.get("state") == "stale":
            findings.append({
                "finding_id": f"{workflow_id}-artifact-stale-{n['node_id']}",
                "type": "stale_artifact",
                "severity": "info",
                "message": f"{n['label']}: not updated in over {STALE_AFTER_DAYS} days",
                "path": n.get("path"),
                "process_id": None,
            })
    return findings
