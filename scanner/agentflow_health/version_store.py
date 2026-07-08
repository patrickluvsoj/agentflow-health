"""Per-process definition versioning (decisions D10 + D13).

Detection is automatic: content-hash of each definition ref per scan; a change
creates a VersionRecord with the redacted unified diff stored. Labels come from
skill frontmatter semver when present. AI summaries are generated on demand by
`agentflow-health summarize` (never at scan time) and persisted here.
"""
from __future__ import annotations

import difflib
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .redaction import Redactor

MAX_DIFF_LINES = 400
MAX_SNAPSHOT_BYTES = 200_000  # don't snapshot giant definition files


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _aggregate_hash(file_hashes: dict[str, str | None]) -> str:
    raw = "|".join(f"{k}={v}" for k, v in sorted(file_hashes.items()))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


class VersionStore:
    def __init__(self, versions_dir: Path, redactor: Redactor | None = None) -> None:
        self.versions_dir = versions_dir
        self.redactor = redactor or Redactor()

    def _store_file(self, process_id: str) -> Path:
        return self.versions_dir / f"{process_id}.json"

    def load(self, process_id: str) -> dict:
        f = self._store_file(process_id)
        if f.exists():
            try:
                return json.loads(f.read_text())
            except (OSError, json.JSONDecodeError):
                pass
        return {"process_id": process_id, "records": [], "file_snapshots": {}}

    def save(self, store: dict) -> None:
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        self._store_file(store["process_id"]).write_text(json.dumps(store, indent=1))

    def observe(self, process_id: str, definition_refs: list[dict], semver_label: str | None) -> list[dict]:
        """Record a new VersionRecord when definition content changed. Returns all records (newest last)."""
        file_hashes: dict[str, str | None] = {}
        contents: dict[str, str] = {}
        for ref in definition_refs:
            path = ref.get("path")
            if not path:
                continue
            file_hashes[path] = ref.get("hash")
            p = Path(path)
            if ref.get("exists") and p.stat().st_size <= MAX_SNAPSHOT_BYTES:
                try:
                    contents[path] = p.read_text(errors="replace")
                except OSError:
                    pass

        agg = _aggregate_hash(file_hashes)
        store = self.load(process_id)
        records = store["records"]

        if records and records[-1]["hash"] == agg:
            return records  # unchanged

        diff_text, stat = None, None
        if records:
            old_snapshots = store.get("file_snapshots", {})
            chunks, added, removed = [], 0, 0
            for path, new_text in contents.items():
                old_text = old_snapshots.get(path)
                if old_text is None or old_text == new_text:
                    continue
                lines = list(difflib.unified_diff(
                    old_text.splitlines(), new_text.splitlines(),
                    fromfile=f"{path} (v{len(records)})", tofile=f"{path} (v{len(records) + 1})",
                    lineterm="", n=2,
                ))[:MAX_DIFF_LINES]
                added += sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
                removed += sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
                chunks.append("\n".join(lines))
            new_files = [p for p in contents if p not in old_snapshots]
            gone_files = [p for p in old_snapshots if p not in file_hashes]
            if new_files:
                chunks.append("new files: " + ", ".join(new_files))
            if gone_files:
                chunks.append("removed files: " + ", ".join(gone_files))
            diff_text = self.redactor.text("\n\n".join(chunks)) if chunks else None
            stat = f"+{added}/-{removed}"

        records.append({
            "version": f"v{len(records) + 1}",
            "hash": agg,
            "detected_at": _now(),
            "semver_label": semver_label,
            "diff": diff_text,
            "diff_stat": stat,
            "ai_summary": None,
            "ai_semver_suggestion": None,
            "ai_model": None,
            "ai_generated_at": None,
        })
        store["file_snapshots"] = contents
        self.save(store)
        return records

    def records_for_manifest(self, process_id: str) -> list[dict]:
        """Newest-first records without bulky diffs beyond the latest few."""
        records = list(reversed(self.load(process_id)["records"]))
        for i, r in enumerate(records):
            if i >= 5:
                r = dict(r)
                r["diff"] = None
                records[i] = r
        return records

    def attach_summary(self, process_id: str, version: str, summary: str,
                       semver_suggestion: str | None, model: str) -> bool:
        store = self.load(process_id)
        for r in store["records"]:
            if r["version"] == version:
                r["ai_summary"] = summary
                r["ai_semver_suggestion"] = semver_suggestion
                r["ai_model"] = model
                r["ai_generated_at"] = _now()
                self.save(store)
                return True
        return False
