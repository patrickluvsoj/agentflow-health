"""Scan orchestrator: profile -> WorkflowManifests (schema v0.3) + snapshot.

Evidence precedence per process (E1): conforming run records first, then legacy
sessions / cron-output records / jobs state. Partial scans are visibly partial.
No fake values: every field is manifest-backed or explicitly unknown.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from functools import cmp_to_key
from pathlib import Path

import jsonschema

from . import SCHEMA_VERSION, __version__
from .artifact_resolver import artifact_findings, resolve_data_node
from .attribution import attribute_chat_sessions
from .config import ScanConfig, load_schema, profile_theme
from .cron_scanner import job_to_process, load_jobs
from .evidence.cache import EvidenceCache
from .evidence.cron_output_reader import read_cron_output_runs
from .evidence.run_record_reader import read_run_records
from .evidence.session_reader import read_session_runs
from .lineage_linker import build_workflow_runs
from .definition_loader import load_definitions
from .proposer import propose_groupings, write_proposals
from .redaction import Redactor, redact_text
from .skill_scanner import file_hash, resolve_skill_ref
from .script_scanner import _contained_relative_path, resolve_script_ref
from .snapshot_store import SnapshotStore, workflow_snapshot_entry
from .time_utils import latest_iso_utc, normalize_iso_to_utc
from .version_store import VersionStore

STATUS_RANK = {"error": 0, "warning": 1, "unknown": 2, "never_run": 2, "ok": 3}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _log(msg: str) -> None:
    print(f"[agentflow-health] {msg}", file=sys.stderr)


# richer evidence wins when two sources describe the same run instant
_EVIDENCE_RANK = {"run_record": 0, "session": 1, "cron_output": 2, "cron_state": 3, "state_file": 3}


def _stable_suffix(*values: object) -> str:
    payload = "\u0000".join(str(value) for value in values).encode()
    return hashlib.sha256(payload).hexdigest()[:8]


def _dedupe_runs(runs: list[dict], state_run: dict | None) -> list[dict]:
    """Merge evidence sources by execution instant while preserving distinct run-record ids.

    Legacy evidence only has minute precision in places, so cross-source records
    in the same minute can describe the same execution. Conforming run-record
    ids are stronger: two different run-record ids in one minute must survive.
    """
    def day_minute(ts: str | None) -> str:
        normalized, _ = normalize_iso_to_utc(ts, field="started_at")
        return (normalized or "")[:16]

    if state_run is not None:
        runs = runs + [state_run]
    buckets: dict[str, list[dict]] = {}
    undated: list[dict] = []
    for r in runs:
        key = day_minute(r.get("started_at"))
        if not key:
            undated.append(r)
            continue
        buckets.setdefault(key, []).append(r)
    out: list[dict] = []
    for bucket in buckets.values():
        run_records = [r for r in bucket if (r.get("evidence") or {}).get("source") == "run_record"]
        if run_records:
            seen: set[str] = set()
            for r in sorted(run_records, key=lambda x: x.get("run_id") or ""):
                rid = r.get("run_id") or ""
                if rid in seen:
                    continue
                seen.add(rid)
                out.append(r)
            continue
        best = min(bucket, key=lambda r: _EVIDENCE_RANK.get(r["evidence"]["source"], 9))
        out.append(best)
    out.extend(undated)
    out.sort(key=lambda r: r.get("started_at") or "", reverse=True)
    return out


def _normalize_run_times(runs: list[dict], process_id: str) -> list[dict]:
    findings: list[dict] = []
    for run in runs:
        path = (run.get("evidence") or {}).get("path")
        for field in ("started_at", "ended_at"):
            normalized, finding = normalize_iso_to_utc(run.get(field), field=field, path=path)
            run[field] = normalized
            if finding:
                finding["process_id"] = process_id
                finding["finding_id"] = f"{process_id}-{run.get('run_id', 'run')}-{field}-{finding['type']}"
                findings.append(finding)
    return findings


def _process_findings(proc: dict, invalid_records: list[str]) -> list[dict]:
    findings = []
    pid = proc["process_id"]
    for ref in proc["definition_refs"]:
        if ref.get("path") and ref.get("exists") is False:
            kind = ref["kind"]
            findings.append({
                "finding_id": f"{pid}-missing-{kind}",
                "type": "missing_definition",
                "severity": "warning",
                "message": f"{kind} path not found",
                "path": ref["path"],
                "process_id": pid,
            })
    for skill in proc.get("referenced_skills", []):
        if skill.get("exists") is False:
            findings.append({
                "finding_id": f"{pid}-missing-skill-{skill['name']}",
                "type": "missing_definition",
                "severity": "warning",
                "message": f"referenced skill '{skill['name']}' not found",
                "path": None,
                "process_id": pid,
            })
    for msg in invalid_records:
        findings.append({
            "finding_id": f"{pid}-badrecord-{_stable_suffix(msg)}",
            "type": "non_conforming_process",
            "severity": "warning",
            "message": msg,
            "path": None,
            "process_id": pid,
        })
    if not proc["conforming"] and proc["runs"]:
        findings.append({
            "finding_id": f"{pid}-nonconforming",
            "type": "non_conforming_process",
            "severity": "info",
            "message": "process does not emit standard run records yet — history derived from legacy evidence",
            "path": None,
            "process_id": pid,
        })
    if not proc["runs"]:
        findings.append({
            "finding_id": f"{pid}-never-run",
            "type": "never_run",
            "severity": "info",
            "message": f"never run — scheduled {proc.get('schedule') or 'unknown'}, next {proc.get('next_run_at') or 'unknown'}",
            "path": None,
            "process_id": pid,
        })
    return findings


def _resolve_declared_ref(cfg: ScanConfig, ref: dict) -> dict:
    kind = ref.get("kind")
    raw_path = ref.get("path")
    if kind == "script":
        resolved = resolve_script_ref(cfg.scripts_dir, raw_path)
        if resolved:
            return resolved
        return {"kind": "script", "path": None, "exists": False, "hash": None, "version_label": None}
    if kind == "skill":
        skill_name = raw_path or ref.get("name")
        if isinstance(skill_name, str) and skill_name:
            skill = resolve_skill_ref(cfg.skills_dir, skill_name)
            return {
                "kind": "skill",
                "path": skill["path"],
                "exists": skill["exists"],
                "hash": file_hash(Path(skill["path"])) if skill["path"] else None,
                "version_label": skill.get("version"),
            }
        return {"kind": "skill", "path": None, "exists": False, "hash": None, "version_label": None}
    resolved_path = _contained_relative_path(cfg.profile, raw_path)
    exists = resolved_path.exists() if resolved_path else False
    return {
        "kind": kind if kind in {"script", "skill", "cron_prompt", "config"} else "config",
        "path": str(resolved_path) if resolved_path else None,
        "exists": exists,
        "hash": file_hash(resolved_path) if resolved_path and exists else None,
        "version_label": None,
    }


def build_declared_process(stage: dict, cfg: ScanConfig, cache: EvidenceCache) -> tuple[dict, list[dict]]:
    pid = stage["process_id"]
    refs = [_resolve_declared_ref(cfg, ref) for ref in stage.get("definition_refs") or [] if isinstance(ref, dict)]
    skills = [resolve_skill_ref(cfg.skills_dir, skill) for skill in stage.get("referenced_skills") or [] if isinstance(skill, str)]
    record_runs, invalid_records = read_run_records(cfg.run_records_dir, pid, cache)
    runs = sorted(record_runs, key=lambda r: r.get("started_at") or "", reverse=True)
    status = "never_run"
    if runs:
        statuses = [r.get("status") for r in runs]
        status = "error" if "error" in statuses else ("ok" if any(s == "ok" for s in statuses) else "unknown")
    proc = {
        "process_id": pid,
        "type": "stage",
        "name": stage.get("name", pid),
        "role": stage.get("role"),
        "status": status,
        "enabled": stage.get("enabled") if isinstance(stage.get("enabled"), bool) else None,
        "gating": stage.get("gating"),
        "evidence_contract": stage.get("evidence_contract") or {"source": "run_record"},
        "schedule": None,
        "next_run_at": None,
        "definition_refs": refs,
        "referenced_skills": skills,
        "runtime": {},
        "current_version": None,
        "versions": [],
        "runs": runs,
        "conforming": bool(record_runs),
    }
    timestamp_findings = _normalize_run_times(proc["runs"], pid)
    findings = _process_findings(proc, invalid_records) + timestamp_findings
    return proc, findings


def _normalize_edges(edges: list[dict]) -> list[dict]:
    normalized: list[dict] = []
    for edge in edges:
        normalized.append({
            "from": edge.get("from"),
            "to": edge.get("to"),
            "provenance": edge.get("provenance") or "legacy_definition",
            "confidence": edge.get("confidence") or "low",
            "direction_status": edge.get("direction_status") or "confirmed",
        })
    return normalized


def _rollup(processes: list[dict], findings: list[dict]) -> str:
    """Rollup precedence (design decision 2A): error > warning > unknown > ok."""
    worst = 3
    for p in processes:
        worst = min(worst, STATUS_RANK.get(p["status"], 2))
    if any(f["severity"] == "critical" for f in findings):
        worst = 0
    elif any(f["type"] in ("missing_artifact",) for f in findings):
        worst = min(worst, 1)
    return {0: "error", 1: "warning", 2: "unknown", 3: "ok"}[worst]


def build_process(job: dict, cfg: ScanConfig, cache: EvidenceCache) -> tuple[dict, list[dict]]:
    proc = job_to_process(job)
    pid = proc["process_id"]
    jmeta = proc["_job"]

    # definition refs: script + primary skill + cron prompt (virtual)
    refs: list[dict] = []
    script_ref = resolve_script_ref(cfg.scripts_dir, jmeta.get("script"))
    if script_ref:
        refs.append(script_ref)
    proc["referenced_skills"] = [resolve_skill_ref(cfg.skills_dir, s["name"]) for s in proc["referenced_skills"]]
    primary_skill = jmeta.get("skill")
    for skill in proc["referenced_skills"]:
        if skill["exists"] and (skill["name"] == primary_skill or len(proc["referenced_skills"]) == 1):
            from pathlib import Path
            refs.append({
                "kind": "skill",
                "path": skill["path"],
                "exists": True,
                "hash": file_hash(Path(skill["path"])),
                "version_label": skill.get("version"),
            })
    proc["definition_refs"] = refs

    # evidence: run records (conforming) -> sessions -> cron output -> jobs state
    record_runs, invalid_records = read_run_records(cfg.run_records_dir, pid, cache)
    proc["conforming"] = bool(record_runs)
    session_runs = read_session_runs(cfg.sessions_dir, cache, cron_id=pid)
    for r in session_runs:
        r["process_id"] = pid
    cronout_runs = read_cron_output_runs(cfg.cron_output_dir, pid, cache)

    state_run = None
    state_error = None
    if jmeta.get("last_error"):
        state_error, _ = redact_text(jmeta["last_error"][:500])
    if jmeta.get("last_run_at"):
        state_run = {
            "run_id": f"state-{pid}-{jmeta['last_run_at'][:19]}",
            "process_id": pid,
            "started_at": jmeta["last_run_at"],
            "ended_at": None,
            "status": {"ok": "ok", "error": "error"}.get(jmeta.get("last_status"), "unknown"),
            "error": {"message": state_error, "failing_step_index": None} if state_error else None,
            "evidence": {"source": "cron_state", "path": str(cfg.jobs_file), "legacy": True},
            "trace": None,
            "io": {"inputs": [], "outputs": []},
        }

    # Canonicalize every candidate before minute-bucket reconciliation so two
    # offset spellings of the same instant cannot survive as duplicate evidence.
    run_candidates = record_runs + session_runs + cronout_runs + ([state_run] if state_run else [])
    timestamp_findings = _normalize_run_times(run_candidates, pid)

    # prefer richer evidence for the same canonical UTC run instant; keep all
    # distinct conforming run-record ids even when they share a minute.
    runs = _dedupe_runs(run_candidates, None)

    # the freshest evidence wins the error message: overlay jobs-state error on the latest run if richer detail exists there
    if runs and state_run and state_error:
        latest = runs[0]
        if latest.get("started_at", "")[:16] == (state_run.get("started_at") or "")[:16] and latest is not state_run:
            if latest.get("status") != "error":
                latest["status"] = "error"
            existing = (latest.get("error") or {}).get("message", "")
            if len(state_error) > len(existing):
                latest["error"] = {
                    "message": state_error,
                    "failing_step_index": (latest.get("error") or {}).get("failing_step_index"),
                }

    proc["runs"] = runs
    runs.sort(key=lambda r: r.get("started_at") or "", reverse=True)
    if not runs:
        proc["status"] = "never_run"
    findings = _process_findings(proc, invalid_records) + timestamp_findings
    return proc, findings


def assemble_workflow(definition: dict, processes: list[dict], version_store: VersionStore,
                      snapshot_store: SnapshotStore, scanned_at: str, cfg: ScanConfig,
                      partial: bool, theme: str | None, cache: EvidenceCache,
                      redactor: Redactor, chat_runs: list[dict] | None = None,
                      extra_findings: list[dict] | None = None) -> dict:
    wid = definition["workflow_id"]
    by_id = {p["process_id"]: p for p in processes}
    member_processes = [by_id[pid] for pid in definition.get("process_ids", []) if pid in by_id]
    declared_findings: list[dict] = []
    for stage in definition.get("declared_processes") or []:
        if not isinstance(stage, dict):
            continue
        stage_proc, stage_findings = build_declared_process(stage, cfg, cache)
        member_processes.append(stage_proc)
        declared_findings.extend(stage_findings)

    # chat-attributed runs become a synthetic skill-process (job-applier style workflows)
    if chat_runs:
        chat_pid = definition.get("chat_process_id") or f"{wid}-chat"
        skill_name = definition.get("primary_skill") or "chat"
        from .skill_scanner import resolve_skill_ref as _rs
        skill_ref = _rs(cfg.skills_dir, skill_name)
        statuses = [r["status"] for r in chat_runs]
        chat_proc = {
            "process_id": chat_pid,
            "type": "skill",
            "name": f"{skill_name} (chat sessions)",
            "status": "error" if "error" in statuses else ("ok" if "ok" in statuses else "unknown"),
            "schedule": None,
            "next_run_at": None,
            "definition_refs": [{
                "kind": "skill", "path": skill_ref["path"], "exists": skill_ref["exists"],
                "hash": None, "version_label": skill_ref["version"],
            }] if skill_ref["exists"] else [],
            "referenced_skills": [skill_ref],
            "runtime": {},
            "current_version": skill_ref.get("version"),
            "versions": [],
            "runs": sorted(chat_runs, key=lambda r: r.get("started_at") or "", reverse=True),
            "conforming": False,
        }
        member_processes = member_processes + [chat_proc]

    # Normalize all run timestamps before lineage, sorting, and index derivation.
    timestamp_findings: list[dict] = []
    for proc in member_processes:
        timestamp_findings.extend(_normalize_run_times(proc.get("runs", []), proc["process_id"]))
        proc.get("runs", []).sort(key=lambda r: r.get("started_at") or "", reverse=True)

    # versions per process
    for proc in member_processes:
        semver = next((r.get("version_label") for r in proc["definition_refs"] if r.get("version_label")), None)
        records = version_store.observe(proc["process_id"], proc["definition_refs"], semver)
        proc["versions"] = version_store.records_for_manifest(proc["process_id"])
        proc["current_version"] = (records[-1].get("semver_label") or records[-1]["version"]) if records else None

    data_nodes = [resolve_data_node(n) for n in definition.get("data_nodes", [])]
    edges = _normalize_edges(definition.get("edges", []))
    workflow_runs, anchor = build_workflow_runs(wid, member_processes, edges, data_nodes,
                                                definition.get("anchor_process_id"))

    findings: list[dict] = []
    findings.extend(timestamp_findings)
    findings.extend(declared_findings)
    findings.extend(definition.get("_definition_findings", []))
    if extra_findings:
        findings.extend(extra_findings)
    for proc in member_processes:
        findings.extend(proc.pop("_findings", []))
    findings.extend(artifact_findings(wid, data_nodes))

    # strip internal keys
    clean_processes = []
    for proc in member_processes:
        proc = {k: v for k, v in proc.items() if not k.startswith("_")}
        for run in proc["runs"]:
            run.pop("_attribution", None)
        clean_processes.append(proc)

    status = _rollup(clean_processes, findings)
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "workflow_id": wid,
        "name": definition.get("name", wid),
        "summary": definition.get("summary"),
        "source_system": definition.get("source_system", "hermes_cron"),
        "definition_status": definition.get("status", "single"),
        "status": status,
        "owner": definition.get("owner"),
        "anchor_process_id": anchor,
        "primary_skill": definition.get("primary_skill"),
        "processes": clean_processes,
        "data_nodes": data_nodes,
        "edges": edges,
        "workflow_runs": workflow_runs,
        "health_findings": findings,
        "what_changed": None,
        "last_known_good": None,
        "scanner_metadata": {
            "scanner_version": __version__,
            "scanned_at": scanned_at,
            "profile_path": str(cfg.profile),
            "connector": "hermes",
            "partial": partial,
            "evidence_reused": cache.reused,
            "evidence_derived": cache.derived,
            "redactions_applied": redactor.applied,
            "profile_theme": theme,
        },
    }
    # last-known-good + what-changed
    lkg = snapshot_store.last_known_good(wid)
    manifest["last_known_good"] = {"snapshot_ts": lkg["snapshot_ts"], "status": lkg["status"]} if lkg else None
    manifest["what_changed"] = SnapshotStore.what_changed(workflow_snapshot_entry(manifest), lkg)
    return manifest


def definition_coverage_gap_findings(definition: dict, proposals: list[dict]) -> list[dict]:
    if definition.get("status") != "confirmed":
        return []
    confirmed = set(definition.get("process_ids") or [])
    if not confirmed:
        return []
    findings: list[dict] = []
    wid = definition.get("workflow_id", "workflow")
    for proposal in proposals:
        candidate = set(proposal.get("process_ids") or [])
        if len(candidate) < 2:
            continue
        overlap = confirmed & candidate
        missing = sorted(candidate - confirmed)
        # Treat proposer overlap as high confidence only when the confirmed
        # definition covers at least half of the candidate. Broad clusters from
        # generic shared paths (for example a common profile root) are not
        # actionable workflow-membership evidence.
        high_confidence = bool(candidate) and len(overlap) * 2 >= len(candidate)
        if high_confidence and missing:
            findings.append({
                "finding_id": f"{wid}-definition-coverage-gap-{_stable_suffix(*sorted(candidate))}",
                "type": "definition_coverage_gap",
                "severity": "warning",
                "message": "Confirmed definition overlaps a high-confidence scanner candidate with additional unconfirmed process ids: " + ", ".join(missing),
                "path": None,
                "process_id": None,
                "code": "AFH-DEF-COVERAGE-001",
                "pointer": "/process_ids",
                "expected": "confirmed members reviewed against high-confidence proposer candidates",
                "got": ", ".join(sorted(candidate)),
                "next_action": "Review whether the confirmed workflow membership is intentionally narrower; do not auto-edit direction or membership.",
            })
    return findings


def _compare_index(a: dict, b: dict) -> int:
    ra = STATUS_RANK.get(a["status"], 2)
    rb = STATUS_RANK.get(b["status"], 2)
    if ra != rb:
        return -1 if ra < rb else 1
    la = a.get("last_run_at") or ""
    lb = b.get("last_run_at") or ""
    if la != lb:
        return -1 if la > lb else 1
    na = (a.get("name") or "").casefold()
    nb = (b.get("name") or "").casefold()
    if na != nb:
        return -1 if na < nb else 1
    ia = (a.get("workflow_id") or "").casefold()
    ib = (b.get("workflow_id") or "").casefold()
    return (ia > ib) - (ia < ib)


def run_scan(cfg: ScanConfig) -> dict:
    scanned_at = _now()
    theme = profile_theme(cfg.profile)
    cache = EvidenceCache(cfg.cache_dir, enabled=not cfg.full)
    redactor = Redactor()
    version_store = VersionStore(cfg.versions_dir, redactor)
    snapshot_store = SnapshotStore(cfg.snapshots_dir)

    _log(f"scanning profile {cfg.profile}")
    if not cfg.profile.is_dir():
        _log(f"WARNING: profile path does not exist: {cfg.profile} — the scan will be empty and partial")
    jobs, cron_findings = load_jobs(cfg.jobs_file)
    partial = any(f["severity"] == "critical" for f in cron_findings)

    processes: list[dict] = []
    for job in jobs:
        proc, findings = build_process(job, cfg, cache)
        proc["_findings"] = findings
        processes.append(proc)
    _log(f"processes discovered: {len(processes)}")

    # groupings: confirmed + proposed definitions; propose new ones from path signals
    proposals = propose_groupings(processes, cfg.scripts_dir)
    n_props = write_proposals(cfg.workflows_dir, proposals)
    if n_props:
        _log(f"wrote {n_props} new grouping proposal(s) to {cfg.workflows_dir}")
    definitions_result = load_definitions(cfg.workflows_dir)
    definitions = definitions_result.valid

    # chat-session attribution for confirmed workflows with a primary skill (D15/D16)
    chat_by_workflow, attribution_report = attribute_chat_sessions(cfg.sessions_dir, definitions, cache)

    grouped_ids: set[str] = set()
    manifests: list[dict] = []
    snapshot_entries: dict[str, dict] = {}

    for definition in definitions:
        if definition.get("status") not in ("confirmed", "proposed"):
            continue
        member_ids = [pid for pid in definition.get("process_ids", [])]
        if definition["status"] == "confirmed":
            grouped_ids.update(member_ids)
        m = assemble_workflow(definition, processes, version_store, snapshot_store, scanned_at,
                              cfg, partial, theme, cache, redactor,
                              chat_runs=chat_by_workflow.get(definition["workflow_id"]),
                              extra_findings=definition_coverage_gap_findings(definition, proposals))
        manifests.append(m)

    # ungrouped processes -> single-process workflows (nothing invisible)
    for proc in processes:
        if proc["process_id"] in grouped_ids:
            continue
        single_def = {
            "workflow_id": f"single-{proc['process_id']}",
            "name": proc["name"],
            "summary": None,
            "status": "single",
            "source_system": "hermes_cron",
            "process_ids": [proc["process_id"]],
            "data_nodes": [],
            "edges": [],
            "anchor_process_id": proc["process_id"],
        }
        m = assemble_workflow(single_def, processes, version_store, snapshot_store, scanned_at,
                              cfg, partial, theme, cache, redactor)
        # cron-level critical findings (missing/malformed jobs file) attach to every workflow scan run
        manifests.append(m)

    # global cron findings go on every manifest so partial scans are visible everywhere
    for m in manifests:
        m["health_findings"] = cron_findings + m["health_findings"]
        if partial:
            m["scanner_metadata"]["partial"] = True
        snapshot_entries[m["workflow_id"]] = workflow_snapshot_entry(m)

    # validate + write
    validator = jsonschema.Draft202012Validator(load_schema("manifest.schema.json"))
    cfg.manifests_dir.mkdir(parents=True, exist_ok=True)
    index = []
    for m in manifests:
        errors = sorted(validator.iter_errors(m), key=lambda e: e.json_path)
        if errors:
            raise SystemExit(f"manifest {m['workflow_id']} failed schema validation: {errors[0].message} at {errors[0].json_path}")
        manifest_path = (cfg.manifests_dir / f"{m['workflow_id']}.json").resolve()
        try:
            manifest_path.relative_to(cfg.manifests_dir.resolve())
        except ValueError as exc:  # defense in depth if schema validation changes
            raise SystemExit(f"unsafe workflow_id path: {m['workflow_id']}") from exc
        manifest_path.write_text(json.dumps(m, indent=1))
        last_run_at = latest_iso_utc([r for p in m["processes"] for r in p["runs"]])
        index.append({
            "workflow_id": m["workflow_id"], "name": m["name"], "status": m["status"],
            "definition_status": m["definition_status"],
            "failing_process": next((p["name"] for p in m["processes"] if p["status"] == "error"), None),
            "last_run_at": last_run_at,
            "missing_artifacts": sum(1 for n in m["data_nodes"] if n["state"] == "missing"),
            "process_count": len(m["processes"]),
        })

    # The manifest directory is scanner-owned output. Remove files that are no
    # longer reachable from the new index (for example superseded `single-*`
    # manifests after a confirmed grouping lands) so direct-path readers cannot
    # observe stale schema versions or obsolete workflow identities.
    current_manifest_names = {f"{m['workflow_id']}.json" for m in manifests}
    for stale_manifest in cfg.manifests_dir.glob("*.json"):
        if stale_manifest.name not in current_manifest_names:
            stale_manifest.unlink()

    summary = {
        "workflows": len(manifests),
        "errors": sum(1 for m in manifests if m.get("status") == "error"),
        "warnings": sum(1 for m in manifests if m.get("status") == "warning"),
        "invalid_definitions": len(definitions_result.invalid),
        "unlinked_evidence": sum(1 for m in manifests if m.get("definition_status") == "single"),
        "partial": partial,
    }
    index_doc = {
        "generated_at": scanned_at,
        "scanner_version": __version__,
        "profile_path": str(cfg.profile),
        "profile_theme": theme,
        "partial": partial,
        "summary": summary,
        "evidence_reused": cache.reused,
        "evidence_derived": cache.derived,
        "redactions_applied": redactor.applied,
        "attribution": attribution_report,
        "workflows": sorted(index, key=cmp_to_key(_compare_index)),
    }
    (cfg.manifests_dir.parent / "index.json").write_text(json.dumps(index_doc, indent=1))

    snapshot_store.write(snapshot_entries, __version__, partial)
    _log(f"workflows: {len(manifests)} | findings: {sum(len(m['health_findings']) for m in manifests)} "
         f"| evidence reused {cache.reused} / derived {cache.derived} | redactions {redactor.applied}"
         f"{' | PARTIAL SCAN' if partial else ''}")
    _log(f"manifests -> {cfg.manifests_dir}")
    return index_doc
