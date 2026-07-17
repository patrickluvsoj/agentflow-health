"""Parse Hermes cron jobs.json into cron Processes (metadata only, read-only)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_jobs(jobs_file: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (jobs, findings). Missing/malformed files are findings, never crashes."""
    findings: list[dict[str, Any]] = []
    if not jobs_file.exists():
        findings.append({
            "finding_id": "cron-jobs-missing",
            "type": "missing_source",
            "severity": "critical",
            "message": f"Cron jobs file not found: {jobs_file}",
            "path": str(jobs_file),
            "process_id": None,
        })
        return [], findings
    try:
        data = json.loads(jobs_file.read_text())
    except json.JSONDecodeError as e:
        findings.append({
            "finding_id": "cron-jobs-malformed",
            "type": "parse_error",
            "severity": "critical",
            "message": f"Cron jobs file could not be parsed: {e}",
            "path": str(jobs_file),
            "process_id": None,
        })
        return [], findings

    if isinstance(data, list):
        jobs = data
    elif isinstance(data, dict):
        jobs = data.get("jobs", list(data.values()))
    else:
        jobs = []
    return [j for j in jobs if isinstance(j, dict)], findings


def job_to_process(job: dict[str, Any]) -> dict[str, Any]:
    """Map one cron job to a Process skeleton (definition refs resolved later)."""
    schedule = job.get("schedule_display") or (job.get("schedule") or {}).get("display")
    last_status = job.get("last_status")
    status = {"ok": "ok", "error": "error"}.get(last_status, "never_run" if job.get("last_run_at") is None else "unknown")
    return {
        "process_id": job.get("id", "unknown"),
        "type": "cron",
        "name": job.get("name", job.get("id", "unnamed cron")),
        "status": status,
        "enabled": job.get("enabled") if isinstance(job.get("enabled"), bool) else None,
        "schedule": schedule,
        "next_run_at": job.get("next_run_at"),
        "definition_refs": [],  # filled by skill/script scanners
        "referenced_skills": [{"name": s} for s in (job.get("skills") or [])],
        "runtime": {
            "model": job.get("model"),
            "provider": job.get("provider"),
            "toolsets": job.get("enabled_toolsets"),
            "workdir": job.get("workdir"),
            "no_agent": bool(job.get("no_agent")),
        },
        "current_version": None,
        "versions": [],
        "runs": [],
        "conforming": False,
        # carried for evidence readers, stripped before manifest write:
        "_job": {
            "prompt": job.get("prompt"),
            "skill": job.get("skill"),
            "script": job.get("script"),
            "last_run_at": job.get("last_run_at"),
            "last_status": last_status,
            "last_error": job.get("last_error"),
        },
    }
