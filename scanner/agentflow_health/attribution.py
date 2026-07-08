"""Chat-session attribution (decisions D15 + D16).

Match ONLY the workflow's distinctive primary skill — never shared toolset
skills (google-workspace, obsidian, ...) which appear across ordinary sessions.
Precision over recall: misses land in the Unattributed pool; false positives
are detachable via the WorkflowDefinition's `detached_sessions` list, which
survives rescans. A hit-rate report is emitted so precision is measured before
the UI trusts it.
"""
from __future__ import annotations

from pathlib import Path

from .evidence.session_reader import chat_session_files, parse_session

MAX_SCAN_BYTES = 2 * 1024 * 1024  # cheap byte scan bound per session


def session_mentions_skill(path: Path, primary_skill: str) -> bool:
    try:
        if path.stat().st_size > MAX_SCAN_BYTES:
            with path.open("rb") as f:
                blob = f.read(MAX_SCAN_BYTES)
        else:
            blob = path.read_bytes()
    except OSError:
        return False
    return primary_skill.encode() in blob


def attribute_chat_sessions(sessions_dir: Path, definitions: list[dict], cache) -> tuple[dict[str, list[dict]], dict]:
    """Return ({workflow_id: [ProcessRun]}, hit_rate_report)."""
    files = chat_session_files(sessions_dir)
    by_workflow: dict[str, list[dict]] = {}
    attributed_files: set[str] = set()

    for d in definitions:
        primary = d.get("primary_skill")
        if not primary or d.get("status") != "confirmed":
            continue
        detached = set(d.get("detached_sessions", []))
        matches: list[dict] = []
        for f in files:
            if f.name in detached or not session_mentions_skill(f, primary):
                continue
            run = cache.get_or_derive(f, parse_session)
            run = dict(run)
            run["process_id"] = d.get("chat_process_id") or f"{d['workflow_id']}-chat"
            run["_attribution"] = "guessed"
            matches.append(run)
            attributed_files.add(f.name)
        if matches:
            by_workflow[d["workflow_id"]] = matches

    report = {
        "total_chat_sessions": len(files),
        "attributed": len(attributed_files),
        "unattributed": len(files) - len(attributed_files),
        "per_workflow": {wid: len(runs) for wid, runs in by_workflow.items()},
    }
    return by_workflow, report
