"""Derive redacted SessionTraces from Hermes session JSONs (agentic runs).

Privacy (D14): only the derived, redacted trace persists; raw session content
never leaves ~/.hermes/sessions. Structure-preserving redaction: a sensitive
step keeps its position, tool name, and status — only detail is redacted.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..redaction import REDACTED, redact_text

MAX_DETAIL_CHARS = 300
MAX_SESSION_BYTES = 5 * 1024 * 1024  # bounded parse; larger files -> state-only

_SESSION_CRON_RE = re.compile(r"^session_cron_(?P<cron>.+?)_(?P<ts>\d{8}_\d{6})\.json$")
_ERROR_MARK = re.compile(r"\b(?:[A-Za-z]*Error|Traceback|Exception|FAILED)\b")
_DELEGATION = re.compile(r"(?i)\b(delegate|subagent|spawn_agent)\b")
_KANBAN = re.compile(r"(?i)\bkanban\b")


def cron_id_from_filename(path: Path) -> str | None:
    m = _SESSION_CRON_RE.match(path.name)
    return m.group("cron") if m else None


def _step_from_tool_call(index: int, name: str, args_text: str, result_text: str | None) -> dict:
    combined = f"{args_text or ''}\n{result_text or ''}"
    status = "error" if _ERROR_MARK.search(result_text or "") else "ok"
    detail_raw = (result_text or args_text or "")[:MAX_DETAIL_CHARS]
    detail, n_red = redact_text(detail_raw)
    redacted = n_red > 0
    if redacted:
        detail = REDACTED
    return {
        "index": index,
        "kind": "tool_call",
        "name": name,
        "status": status,
        "duration_s": None,
        "detail": detail,
        "redacted": redacted,
        "_combined": combined,  # stripped before persisting; used for badges
    }


def parse_session(path: Path) -> dict:
    """Derive a ProcessRun fragment (with trace) from a session file."""
    run_id = f"session-{path.stem}"
    base = {
        "run_id": run_id,
        "process_id": cron_id_from_filename(path) or "",
        "started_at": None,
        "ended_at": None,
        "status": "unknown",
        "error": None,
        "evidence": {"source": "session", "path": str(path), "legacy": True},
        "trace": None,
        "io": {"inputs": [], "outputs": []},
    }
    try:
        if path.stat().st_size > MAX_SESSION_BYTES:
            base["error"] = {"message": "session too large for trace derivation — open locally", "failing_step_index": None}
            return base
        data = json.loads(path.read_text(errors="replace"))
    except (OSError, json.JSONDecodeError) as e:
        base["status"] = "unknown"
        base["error"] = {"message": f"session unreadable: {e.__class__.__name__}", "failing_step_index": None}
        return base

    base["started_at"] = data.get("session_start")
    base["ended_at"] = data.get("last_updated")
    messages = data.get("messages") or []

    steps: list[dict] = []
    index = 0
    pending: dict[str, int] = {}  # tool_call_id -> step position
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role == "assistant":
            for tc in msg.get("tool_calls") or []:
                fn = (tc.get("function") or {}) if isinstance(tc, dict) else {}
                name = fn.get("name") or "tool"
                args = fn.get("arguments") or ""
                step = _step_from_tool_call(index, str(name), str(args), None)
                if isinstance(tc, dict) and tc.get("id"):
                    pending[tc["id"]] = len(steps)
                steps.append(step)
                index += 1
        elif role == "tool":
            pos = pending.get(msg.get("tool_call_id", ""))
            content = msg.get("content")
            text = content if isinstance(content, str) else json.dumps(content)[:MAX_DETAIL_CHARS] if content else ""
            if pos is not None and pos < len(steps):
                updated = _step_from_tool_call(steps[pos]["index"], steps[pos]["name"], "", text)
                updated["_combined"] = steps[pos]["_combined"] + "\n" + (text or "")
                steps[pos] = updated

    badges = []
    all_text = "\n".join(s.get("_combined", "") + " " + s.get("name", "") for s in steps)
    if _DELEGATION.search(all_text):
        badges.append("delegation")
    if _KANBAN.search(all_text):
        badges.append("kanban")
    for s in steps:
        s.pop("_combined", None)

    failing = None
    for s in steps:
        if s["status"] == "error":
            failing = s["index"]
    status = "error" if failing is not None else ("ok" if steps or messages else "unknown")

    base["status"] = status
    if failing is not None:
        fail_step = next(s for s in steps if s["index"] == failing)
        base["error"] = {
            "message": f"step {failing + 1}/{len(steps)} — {fail_step['name']} failed",
            "failing_step_index": failing,
        }
    base["trace"] = {
        "steps": steps,
        "failing_step_index": failing,
        "badges": badges,
        "message_count": data.get("message_count") or len(messages),
        "model": data.get("model"),
    }
    return base


def read_session_runs(sessions_dir: Path, cache, cron_id: str | None = None) -> list[dict]:
    """All session-backed runs; cron_id filters to one cron's sessions."""
    if not sessions_dir.is_dir():
        return []
    pattern = f"session_cron_{cron_id}_*.json" if cron_id else "session_cron_*.json"
    return [cache.get_or_derive(p, parse_session) for p in sorted(sessions_dir.glob(pattern))]


def chat_session_files(sessions_dir: Path) -> list[Path]:
    """Non-cron sessions (for D15/D16 attribution)."""
    if not sessions_dir.is_dir():
        return []
    return [
        p for p in sorted(sessions_dir.glob("session_*.json"))
        if not p.name.startswith("session_cron_") and p.name != "sessions.json"
    ]
