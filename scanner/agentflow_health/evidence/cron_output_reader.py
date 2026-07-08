"""Read per-run cron output records: ~/.hermes/profiles/<p>/cron/output/<cron-id>/<ts>.md

These exist for EVERY cron run including no_agent runs (which write no session
files) — the primary run-history source for the dogfood pipeline. Format is
markdown with a header line like:

    # Cron Job: MWF Industry + Business Analysis to Knowledge OS (FAILED)
    **Job ID:** c01f82012dd3
    **Run Time:** 2026-07-03 09:14:22

Parsing is tolerant: unknown formats degrade to a state-only run, never crash.
"""
from __future__ import annotations

import re
from pathlib import Path

from ..redaction import redact_text

_HEADER_RE = re.compile(r"^#\s*Cron Job:\s*(?P<name>.*?)(?:\s*\((?P<status>[A-Z ]+)\))?\s*$", re.MULTILINE)
_RUNTIME_RE = re.compile(r"\*\*Run Time:\*\*\s*([0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9:]{5,8})")
_ERROR_LINE_RE = re.compile(
    r"^.*\b(?:[A-Za-z]*Error|ERROR|Traceback|Exception|FAILED|exited with code [1-9])\b.*$",
    re.MULTILINE,
)


def _status_from_header(status_word: str | None, body: str) -> str:
    if status_word:
        s = status_word.strip().upper()
        if "FAIL" in s or "ERROR" in s:
            return "error"
        if "OK" in s or "SUCCESS" in s or "COMPLETE" in s:
            return "ok"
    # No explicit marker: heuristically OK unless the body screams otherwise.
    return "error" if "ERROR:" in body or "Traceback (most recent call last)" in body else "ok"


def parse_cron_output(path: Path) -> dict:
    """Derive a plain-dict ProcessRun fragment from one run .md (cache-friendly)."""
    process_id = path.parent.name
    run_id = f"cronout-{process_id}-{path.stem}"
    try:
        text = path.read_text(errors="replace")
    except OSError as e:
        return {
            "run_id": run_id, "process_id": process_id, "started_at": None, "ended_at": None,
            "status": "unknown",
            "error": {"message": f"unreadable run record: {e}", "failing_step_index": None},
            "evidence": {"source": "cron_output", "path": str(path), "legacy": True},
            "trace": None, "io": {"inputs": [], "outputs": []},
        }

    header = _HEADER_RE.search(text)
    status = _status_from_header(header.group("status") if header else None, text)
    started = None
    m = _RUNTIME_RE.search(text)
    if m:
        started = m.group(1).replace(" ", "T")

    error = None
    if status == "error":
        # Prefer the loudest concrete error line; keep it short.
        lines = _ERROR_LINE_RE.findall(text)
        best = None
        for line in lines:
            stripped = line.strip().lstrip("#*- ")
            if "Error" in stripped or "ERROR" in stripped or "exited with code" in stripped:
                best = stripped
                if "Error" in stripped and ":" in stripped:
                    break
        message, _ = redact_text((best or "run failed (see record)")[:500])
        error = {"message": message, "failing_step_index": None}

    return {
        "run_id": run_id,
        "process_id": process_id,
        "started_at": started,
        "ended_at": None,
        "status": status,
        "error": error,
        "evidence": {"source": "cron_output", "path": str(path), "legacy": True},
        "trace": None,
        "io": {"inputs": [], "outputs": []},
    }


def read_cron_output_runs(cron_output_dir: Path, process_id: str, cache) -> list[dict]:
    run_dir = cron_output_dir / process_id
    if not run_dir.is_dir():
        return []
    runs = []
    for md in sorted(run_dir.glob("*.md")):
        runs.append(cache.get_or_derive(md, parse_cron_output))
    return runs
