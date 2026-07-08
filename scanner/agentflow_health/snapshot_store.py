"""Scan snapshots, last-known-good refs, and what-changed (decision D5/June plan).

A snapshot stores per-workflow manifest hashes, definition hashes, and artifact
states. Last-known-good for a workflow = the latest snapshot where its status
was ok and no critical findings. If none exists, the UI says so explicitly.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _manifest_digest(manifest: dict) -> str:
    stable = json.dumps(manifest, sort_keys=True, default=str)
    return hashlib.sha256(stable.encode()).hexdigest()[:16]


def workflow_snapshot_entry(manifest: dict) -> dict:
    return {
        "status": manifest["status"],
        "manifest_hash": _manifest_digest(manifest),
        "definition_hashes": {
            ref["path"]: ref.get("hash")
            for p in manifest["processes"]
            for ref in p.get("definition_refs", [])
            if ref.get("path")
        },
        "artifact_states": {
            n["node_id"]: {"state": n["state"], "mtime": n.get("mtime"), "path": n.get("path")}
            for n in manifest["data_nodes"]
        },
        "critical_findings": sum(1 for f in manifest["health_findings"] if f["severity"] == "critical"),
    }


class SnapshotStore:
    def __init__(self, snapshots_dir: Path) -> None:
        self.snapshots_dir = snapshots_dir

    def write(self, entries: dict[str, dict], scanner_version: str, partial: bool) -> Path:
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        ts = _now()
        snap = {
            "snapshot_id": ts.replace(":", "").replace("+", "Z"),
            "ts": ts,
            "scanner_version": scanner_version,
            "partial": partial,
            "workflows": entries,
        }
        path = self.snapshots_dir / f"{snap['snapshot_id']}.json"
        path.write_text(json.dumps(snap, indent=1))
        return path

    def history(self) -> list[dict]:
        if not self.snapshots_dir.is_dir():
            return []
        snaps = []
        for f in sorted(self.snapshots_dir.glob("*.json")):
            try:
                snaps.append(json.loads(f.read_text()))
            except (OSError, json.JSONDecodeError):
                continue
        return snaps

    def last_known_good(self, workflow_id: str) -> dict | None:
        """Latest snapshot entry where this workflow was ok with zero critical findings."""
        for snap in reversed(self.history()):
            entry = snap.get("workflows", {}).get(workflow_id)
            if entry and entry["status"] == "ok" and entry["critical_findings"] == 0:
                return {"snapshot_ts": snap["ts"], **entry}
        return None

    @staticmethod
    def what_changed(current: dict, lkg: dict | None) -> dict | None:
        """Diff the current snapshot entry against the last-known-good one."""
        if lkg is None:
            return None
        changed_defs = []
        old_defs, new_defs = lkg.get("definition_hashes", {}), current.get("definition_hashes", {})
        for path, h in new_defs.items():
            if path not in old_defs:
                changed_defs.append({"path": path, "change": "added"})
            elif old_defs[path] != h:
                changed_defs.append({"path": path, "change": "modified"})
        for path in old_defs:
            if path not in new_defs:
                changed_defs.append({"path": path, "change": "removed"})
        changed_artifacts = []
        old_a, new_a = lkg.get("artifact_states", {}), current.get("artifact_states", {})
        for nid, st in new_a.items():
            old = old_a.get(nid)
            if old and (old["state"] != st["state"] or old.get("mtime") != st.get("mtime")):
                changed_artifacts.append({
                    "node_id": nid, "path": st.get("path"),
                    "from": old["state"], "to": st["state"],
                })
        return {
            "since": lkg["snapshot_ts"],
            "definition_changes": changed_defs,
            "artifact_changes": changed_artifacts,
            "change_count": len(changed_defs) + len(changed_artifacts),
        }
