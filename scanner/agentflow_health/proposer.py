"""Propose workflow groupings from shared artifact paths (decision D8 — hybrid).

The scanner proposes; the user confirms by setting status: confirmed (or edits)
in .agentflow-health/workflows/<id>.json. Confirmed definitions are the source
of truth; proposals never auto-apply, and the scanner NEVER overwrites an
existing definition file — a rescan that would regroup differently simply
skips groupings already covered by (or colliding with) existing files.
"""
from __future__ import annotations

import hashlib
import json
import os
import ctypes
import errno
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema

from .config import REPO_ROOT, ScanConfig, load_schema
from .cron_scanner import load_jobs
from .definition_loader import load_definitions, validate_definition_data
from .script_scanner import extract_paths, resolve_script_ref, script_referenced_paths


def _slug(name: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")[:48]


def process_path_signals(process: dict, scripts_dir: Path) -> set[str]:
    """Path strings referenced by a process (script text + cron prompt)."""
    signals: set[str] = set()
    job = process.get("_job") or {}
    signals |= extract_paths(job.get("prompt"))
    script = job.get("script")
    if script:
        script_ref = _resolve_cron_script_ref(scripts_dir, script)
        if script_ref is not None and script_ref["exists"]:
            signals |= script_referenced_paths(Path(script_ref["path"]))
    return {p.replace("~", str(Path.home())) for p in signals}


def _resolve_cron_script_ref(scripts_dir: Path, script: Any) -> dict | None:
    try:
        script_ref = resolve_script_ref(scripts_dir, script)
        if script_ref is None:
            return None
        resolved = Path(script_ref["path"])
        if not script_ref["exists"] or not resolved.is_file():
            return None
        return script_ref
    except (OSError, RuntimeError):
        return None


def propose_groupings(processes: list[dict], scripts_dir: Path) -> list[dict]:
    """Group processes that share non-generic path signals into proposed WorkflowDefinitions."""
    signals = {p["process_id"]: process_path_signals(p, scripts_dir) for p in processes}
    by_id = {p["process_id"]: p for p in processes}

    # union-find over shared paths
    parent = {pid: pid for pid in signals}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    pids = list(signals)
    shared: dict[tuple[str, str], set[str]] = {}
    for i, a in enumerate(pids):
        for b in pids[i + 1:]:
            common = signals[a] & signals[b]
            if common:
                union(a, b)
                shared[(a, b)] = common

    groups: dict[str, list[str]] = {}
    for pid in pids:
        groups.setdefault(find(pid), []).append(pid)

    proposals = []
    for members in groups.values():
        if len(members) < 2:
            continue
        members_sorted = sorted(members)
        names = [by_id[m]["name"] for m in members_sorted]
        common_paths = set()
        for (a, b), paths in shared.items():
            if a in members and b in members:
                common_paths |= paths
        data_nodes = [
            {
                "node_id": f"data-{i}",
                "label": Path(p).name or p,
                "kind": "file",
                "path": p,
                "state": "unknown",
                "redacted": False,
            }
            for i, p in enumerate(sorted(common_paths))
        ]
        # direction unknown at proposal time: connect every member to every shared node;
        # the user edits edges when confirming.
        edges = []
        for m in members_sorted:
            for n in data_nodes:
                edges.append({"from": m, "to": n["node_id"]})
        proposals.append({
            "workflow_id": f"proposed-{_slug(names[0])}",
            "name": f"Proposed: {' + '.join(names[:3])}",
            "summary": "Scanner-proposed grouping from shared artifact paths. Confirm and edit edges/direction.",
            "status": "proposed",
            "source_system": "hermes_cron",
            "anchor_process_id": None,
            "primary_skill": None,
            "process_ids": members_sorted,
            "data_nodes": data_nodes,
            "edges": edges,
            "proposed_reason": sorted(common_paths),
        })
    return proposals


def write_proposals(workflows_dir: Path, proposals: list[dict]) -> int:
    """Write proposals that don't collide with existing definitions. Never touch confirmed/edited files."""
    workflows_dir.mkdir(parents=True, exist_ok=True)
    existing = load_definitions(workflows_dir).valid
    covered: set[frozenset] = {frozenset(d.get("process_ids", [])) for d in existing}
    written = 0
    for prop in proposals:
        key = frozenset(prop["process_ids"])
        if any(key <= c or c <= key for c in covered if c):
            continue  # an existing definition already covers (or is covered by) this grouping
        target = workflows_dir / f"{prop['workflow_id']}.json"
        if target.exists():
            continue  # never overwrite an existing definition file, whatever its content
        target.write_text(json.dumps(prop, indent=2))
        written += 1
    return written


# ---------------------------------------------------------------------------
# Release 3: deterministic dry-run/apply scaffolding (evolves this proposer)
# ---------------------------------------------------------------------------

EXAMPLES_DIR = REPO_ROOT / "examples"


def _stage_slug(value: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in value.lower()).strip("-")[:96] or "stage"


def canonical_json(definition: dict[str, Any]) -> str:
    """Deterministic on-disk form: sorted keys, 2-space indent, no trailing newline."""
    return json.dumps(definition, indent=2, sort_keys=True)


@dataclass
class ScaffoldResult:
    definition: dict[str, Any]
    provenance: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)


class DigestPreconditionChanged(RuntimeError):
    """The protected target changed between scaffold validation and replace."""

    def __init__(self, actual_digest: str | None):
        self.actual_digest = actual_digest
        super().__init__(f"target digest changed to {actual_digest or 'missing'}")


def _diag(code: str, pointer: str, message: str, *, severity: str, expected: str,
          got: Any, next_action: str) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "json_pointer": pointer,
        "pointer": pointer,
        "message": message,
        "expected": expected,
        "got": got,
        "next_action": next_action,
    }


def _declared_stages(scripts: list[str], skills: list[str]) -> tuple[list[dict], list[dict]]:
    """Deterministic declared-stage suggestions from explicit script/skill refs.

    Direction is not fabricated; these stages are emitted without edges so the
    scanner surfaces them honestly as never-run declared processes.
    """
    stages: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    for script in sorted(dict.fromkeys(scripts)):
        stage_id = f"stage:script-{_stage_slug(Path(script).stem)}"
        stages.append({
            "process_id": stage_id,
            "type": "stage",
            "name": Path(script).stem.replace("_", " ").replace("-", " ").strip() or script,
            "role": "transform",
            "definition_refs": [{"kind": "script", "path": script}],
            "referenced_skills": [],
            "enabled": True,
            "gating": None,
            "evidence_contract": {"source": "run_record"},
        })
        provenance.append({"target": stage_id, "kind": "declared_process",
                           "provenance": "derived", "confidence": "low"})
    for skill in sorted(dict.fromkeys(skills)):
        stage_id = f"stage:skill-{_stage_slug(skill)}"
        stages.append({
            "process_id": stage_id,
            "type": "stage",
            "name": skill,
            "role": "transform",
            "definition_refs": [],
            "referenced_skills": [skill],
            "enabled": True,
            "gating": None,
            "evidence_contract": {"source": "run_record"},
        })
        provenance.append({"target": stage_id, "kind": "declared_process",
                           "provenance": "derived", "confidence": "low"})
    return stages, provenance


def build_scaffold(cfg: ScanConfig, *, workflow_id: str, cron_ids: list[str],
                   scripts: list[str] | None = None, skills: list[str] | None = None,
                   state_roots: list[str] | None = None) -> ScaffoldResult:
    diagnostics: list[dict[str, Any]] = []
    try:
        jobs, source_findings = load_jobs(cfg.jobs_file)
    except (OSError, UnicodeError):
        jobs = []
        source_findings = [{
            "finding_id": "cron-jobs-unreadable",
            "type": "read_error",
            "severity": "critical",
        }]
    for finding in source_findings:
        if finding.get("severity") != "critical":
            continue
        diagnostics.append(_diag(
            "AFH-SCAFFOLD-CRON-SOURCE", "/process_ids",
            "selected profile cron inventory is unavailable; refusing to scaffold from incomplete source data",
            severity="error",
            expected="a readable, parseable selected profile cron/jobs.json",
            got=finding.get("type") or finding.get("finding_id") or "critical source finding",
            next_action="Repair the selected profile cron/jobs.json or choose the correct --profile, then retry.",
        ))
    known = {j.get("id") for j in jobs if isinstance(j.get("id"), str)}
    jobs_by_id = {j.get("id"): j for j in jobs if isinstance(j.get("id"), str)}

    members: list[str] = []
    for cid in dict.fromkeys(cron_ids):
        if cid in known:
            members.append(cid)
        else:
            diagnostics.append(_diag(
                "AFH-SCAFFOLD-UNRESOLVED-CRON", "/process_ids",
                f"cron id '{cid}' is not present in the selected profile cron/jobs.json",
                severity="warning",
                expected="cron id present in selected profile cron/jobs.json",
                got=cid,
                next_action="Fix --profile or the --crons selection; unresolved ids are not invented into membership.",
            ))
    members = sorted(members)

    for member in members:
        script = jobs_by_id[member].get("script")
        if script is not None and _resolve_cron_script_ref(cfg.scripts_dir, script) is None:
            diagnostics.append(_diag(
                "AFH-SCAFFOLD-SCRIPT-REF", f"/process_ids/{member}",
                "selected cron has an unsafe script reference outside the selected profile scripts root",
                severity="error",
                expected="a relative script path contained by the selected profile scripts directory",
                got="invalid, absolute, traversal, or escaping-symlink script reference",
                next_action="Repair the cron script reference so it resolves inside the selected profile scripts directory, then retry.",
            ))

    provenance: list[dict[str, Any]] = [
        {"target": m, "kind": "process", "provenance": "declared", "confidence": "high"}
        for m in members
    ]

    # Derive shared-path data nodes deterministically (proposer signal reuse).
    signals = {
        m: process_path_signals({"_job": jobs_by_id[m]}, cfg.scripts_dir)
        for m in members
    }
    shared: set[str] = set()
    for i, a in enumerate(members):
        for b in members[i + 1:]:
            shared |= signals[a] & signals[b]
    explicit_roots: set[str] = set()
    for root in state_roots or []:
        if isinstance(root, str) and root:
            explicit_roots.add(root)
            shared.add(root)

    data_nodes: list[dict[str, Any]] = []
    for i, path in enumerate(sorted(shared)):
        node_id = f"data-{i}"
        data_nodes.append({
            "node_id": node_id,
            "label": Path(path).name or path,
            "kind": "file",
            "path": path,
            "state": "unknown",
            "redacted": False,
        })
        provenance.append({
            "target": node_id,
            "kind": "data_node",
            "provenance": "declared" if path in explicit_roots else "derived",
            "confidence": "high" if path in explicit_roots else "medium",
        })

    # Direction is never proven at scaffold time: unresolved, low/unknown.
    edges: list[dict[str, Any]] = []
    for m in members:
        for node in data_nodes:
            edges.append({
                "from": m,
                "to": node["node_id"],
                "provenance": "inferred",
                "confidence": "unknown",
                "direction_status": "unresolved",
            })

    definition: dict[str, Any] = {
        "workflow_id": workflow_id,
        "name": f"Scaffold: {workflow_id}",
        "summary": "Scanner-generated scaffold. Confirm membership and resolve edge direction before setting status to confirmed.",
        "status": "proposed",
        "source_system": "hermes_cron",
        "anchor_process_id": None,
        "primary_skill": None,
        "process_ids": members,
        "data_nodes": data_nodes,
        "edges": edges,
        "proposed_reason": sorted(shared),
    }

    declared, declared_prov = _declared_stages(list(scripts or []), list(skills or []))
    if declared:
        definition["declared_processes"] = declared
        provenance.extend(declared_prov)

    return ScaffoldResult(definition=definition, provenance=provenance, diagnostics=diagnostics)


def _unified_diff(before: str, after: str, from_path: str, to_path: str) -> str:
    import difflib
    return "\n".join(difflib.unified_diff(
        before.splitlines(), after.splitlines(),
        fromfile=from_path, tofile=to_path, lineterm="",
    ))


def _example_json(subdir: str):
    directory = EXAMPLES_DIR / subdir
    if not directory.is_dir():
        return
    for path in sorted(directory.glob("*.json")):
        try:
            yield json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue


def rich_stage_gate_status() -> dict[str, Any]:
    """Evaluate the rich-stage apply gate per non-LinkedIn example workflow.

    Criteria may not be assembled from unrelated fixtures: one materially
    different workflow must independently prove the complete abstraction.
    """
    run_record_validator = jsonschema.Draft202012Validator(load_schema("run-record.schema.json"))
    records = [
        record for record in _example_json("run-records")
        if isinstance(record, dict)
        and record.get("schema_version") == "0.2"
        and run_record_validator.is_valid(record)
    ]
    empty = {
        "declared_stage": False,
        "conforming_v02_record": False,
        "confirmed_edge": False,
        "unresolved_edge": False,
        "redaction_sensitive_artifact": False,
    }
    candidates: list[tuple[int, str, dict[str, bool]]] = []
    for wf in _example_json("workflows"):
        workflow_id = wf.get("workflow_id")
        if not isinstance(workflow_id, str) or "linkedin" in workflow_id.lower():
            continue
        if not validate_definition_data(wf, Path(f"{workflow_id}.json"))["ok"]:
            continue
        declared_ids = {
            stage.get("process_id")
            for stage in wf.get("declared_processes", []) or []
            if isinstance(stage, dict)
            and isinstance(stage.get("process_id"), str)
            and stage.get("role") != "monitor"
        }
        edges = [edge for edge in wf.get("edges", []) or [] if isinstance(edge, dict)]
        redacted_paths = {
            node.get("path")
            for node in wf.get("data_nodes", []) or []
            if isinstance(node, dict)
            and node.get("redacted") is True
            and isinstance(node.get("path"), str)
        }
        for stage_id in sorted(declared_ids):
            matching_records = [
                record for record in records
                if record.get("schema_version") == "0.2"
                and record.get("process_id") == stage_id
            ]
            stage_edges = [
                edge for edge in edges
                if edge.get("from") == stage_id or edge.get("to") == stage_id
            ]
            record_artifacts = [
                artifact
                for record in matching_records
                for artifact in record.get("artifacts", []) or []
                if isinstance(artifact, dict)
            ]
            sensitive = any(
                artifact.get("kind") == "resume_lineage"
                or artifact.get("path") in redacted_paths
                for artifact in record_artifacts
            )
            criteria = {
                "declared_stage": True,
                "conforming_v02_record": bool(matching_records),
                "confirmed_edge": any(
                    edge.get("direction_status") == "confirmed"
                    and edge.get("provenance") in {"definition", "legacy_definition", "runtime"}
                    for edge in stage_edges
                ),
                "unresolved_edge": any(
                    edge.get("direction_status") == "unresolved"
                    and edge.get("provenance") == "inferred"
                    for edge in stage_edges
                ),
                "redaction_sensitive_artifact": sensitive,
            }
            candidates.append((sum(criteria.values()), workflow_id, criteria))

    if not candidates:
        return {"open": False, "workflow_id": None, "criteria": empty}
    _, workflow_id, criteria = sorted(candidates, key=lambda item: (-item[0], item[1]))[0]
    return {
        "open": all(criteria.values()),
        "workflow_id": workflow_id,
        "criteria": criteria,
    }


def scaffold(cfg: ScanConfig, *, workflow_id: str, cron_ids: list[str],
             scripts: list[str] | None = None, skills: list[str] | None = None,
             state_roots: list[str] | None = None, apply: bool = False,
             expect_digest: str | None = None) -> dict[str, Any]:
    result = build_scaffold(
        cfg, workflow_id=workflow_id, cron_ids=cron_ids,
        scripts=scripts, skills=skills, state_roots=state_roots,
    )
    diagnostics = list(result.diagnostics)
    definition = result.definition

    gate = rich_stage_gate_status()
    source_blocked = any(
        diagnostic.get("code") in {"AFH-SCAFFOLD-CRON-SOURCE", "AFH-SCAFFOLD-SCRIPT-REF"}
        and diagnostic.get("severity") == "error"
        for diagnostic in diagnostics
    )
    if source_blocked:
        return {
            "command": "scaffold",
            "workflow_id": workflow_id,
            "mode": "apply" if apply else "dry-run",
            "definition": definition,
            "provenance": result.provenance,
            "diagnostics": diagnostics,
            "diff": None,
            "precondition_digest": None,
            "rich_stage_gate": gate,
            "written": False,
            "path": None,
            "exit_code": 1,
        }
    has_declared = bool(definition.get("declared_processes"))
    rich_apply_blocked = bool(apply and has_declared and not gate["open"])

    # Rich declared-stage suggestions stay reviewable in the candidate, but an
    # apply that requested them is blocked wholesale until the gate opens. Never
    # silently write a reduced cron-only definition.
    if rich_apply_blocked:
        diagnostics.append(_diag(
            "AFH-SCAFFOLD-RICH-GATED", "/declared_processes",
            "declared-stage suggestions are dry-run only until one non-LinkedIn example satisfies every rich-stage criterion",
            severity="error",
            expected="all rich-stage gate criteria satisfied by one non-LinkedIn fixture",
            got={k: v for k, v in gate["criteria"].items() if not v},
            next_action="Run scaffold with --dry-run to review declared-stage suggestions, or add the missing example evidence before applying.",
        ))

    new_text = canonical_json(definition)
    validation = validate_definition_data(definition, Path(f"{workflow_id}.json"))
    if not validation["ok"]:
        return {
            "command": "scaffold",
            "workflow_id": workflow_id,
            "mode": "apply" if apply else "dry-run",
            "definition": definition,
            "provenance": result.provenance,
            "diagnostics": validation["diagnostics"] + diagnostics,
            "diff": None,
            "rich_stage_gate": gate,
            "written": False,
            "path": None,
            "exit_code": 1,
        }

    # workflow_id has passed the strict filename-safe schema before it is used
    # to construct a write target.
    target = cfg.workflows_dir / f"{workflow_id}.json"
    existing_text: str | None = None
    existing_data: dict[str, Any] | None = None
    existing_valid = False
    target_existed = target.exists()
    if target_existed:
        try:
            existing_text = target.read_text()
            parsed = json.loads(existing_text)
            if isinstance(parsed, dict):
                existing_data = parsed
                existing_valid = validate_definition_data(parsed, target)["ok"]
        except (OSError, UnicodeError, json.JSONDecodeError):
            existing_data = None

    diff = None
    precondition_digest = None
    if existing_text is not None:
        precondition_digest = hashlib.sha256(existing_text.encode()).hexdigest()
        canonical_existing = (
            canonical_json(existing_data) if isinstance(existing_data, dict) else existing_text
        )
        diff = _unified_diff(canonical_existing, new_text, str(target), str(target))

    outcome: dict[str, Any] = {
        "command": "scaffold",
        "workflow_id": workflow_id,
        "mode": "apply" if apply else "dry-run",
        "definition": definition,
        "provenance": result.provenance,
        "diagnostics": diagnostics,
        "diff": diff,
        "precondition_digest": precondition_digest,
        "rich_stage_gate": gate,
        "written": False,
        "path": str(target),
        "exit_code": 0,
    }

    if rich_apply_blocked:
        outcome["exit_code"] = 3
        return outcome

    if not apply:
        return outcome

    if target_existed and not existing_valid:
        outcome["exit_code"] = 3
        outcome["diagnostics"] = [_diag(
            "AFH-APPLY-003", "/",
            f"existing definition at {target} is unreadable or malformed; refusing to overwrite unknown user content",
            severity="error",
            expected="a readable valid proposed/confirmed workflow definition",
            got="unreadable or malformed existing file",
            next_action="Repair or move the existing file, then run a fresh --dry-run before applying.",
        )] + diagnostics
        return outcome

    is_confirmed = isinstance(existing_data, dict) and existing_data.get("status") == "confirmed"
    # Bind every replacement to the exact bytes observed above. Confirmed files
    # additionally require the operator-provided digest, but proposed files must
    # also fail closed if another process edits them before the atomic commit.
    replace_precondition = precondition_digest if target_existed else None
    if is_confirmed:
        assert precondition_digest is not None
        current_digest = precondition_digest
        if expect_digest is None:
            outcome["exit_code"] = 3
            outcome["diagnostics"] = [_diag(
                "AFH-APPLY-001", "/", f"confirmed definition already exists at {target}",
                severity="error",
                expected="explicit --expect-digest matching the current confirmed file",
                got=f"sha256:{current_digest}",
                next_action=f"Re-run with --expect-digest {current_digest} to intentionally overwrite the confirmed definition.",
            )] + diagnostics
            return outcome
        if expect_digest != current_digest:
            outcome["exit_code"] = 3
            outcome["diagnostics"] = [_diag(
                "AFH-APPLY-002", "/", "confirmed definition changed since the digest was captured",
                severity="error",
                expected=f"current digest sha256:{current_digest}",
                got=f"sha256:{expect_digest}",
                next_action=f"Review the fresh diff and re-run with --expect-digest {current_digest} if the overwrite is still intended.",
            )] + diagnostics
            return outcome

    try:
        _atomic_write(
            target, new_text,
            expected_digest=replace_precondition,
            expect_absent=not target_existed,
        )
    except DigestPreconditionChanged as drift:
        outcome["exit_code"] = 3
        expected_state = (
            "target still absent"
            if not target_existed
            else f"unchanged digest sha256:{replace_precondition}"
        )
        outcome["diagnostics"] = [_diag(
            "AFH-APPLY-002", "/", "workflow definition target changed immediately before atomic commit",
            severity="error",
            expected=expected_state,
            got=f"sha256:{drift.actual_digest}" if drift.actual_digest else "missing target",
            next_action="Run a fresh --dry-run and review the new diff before applying again.",
        )] + diagnostics
        return outcome
    except OSError as exc:
        outcome["exit_code"] = 1
        outcome["diagnostics"] = [_diag(
            "AFH-APPLY-004", "/", "atomic workflow definition commit failed",
            severity="error",
            expected="same-filesystem temporary write and conditional atomic commit",
            got=type(exc).__name__,
            next_action="Check output-directory permissions and filesystem health, then run a fresh --dry-run before retrying.",
        )] + diagnostics
        return outcome
    outcome["written"] = True
    return outcome


def _target_digest(target: Path) -> str | None:
    try:
        return hashlib.sha256(target.read_bytes()).hexdigest()
    except OSError:
        return None


def _atomic_exchange(source: Path, target: Path) -> None:
    """Atomically exchange two existing same-filesystem paths.

    Existing-target apply needs the displaced bytes after commit so it can bind
    the atomic operation to the reviewed digest. Never fall back to an unsafe
    check-then-replace sequence when the platform lacks an exchange primitive.
    """
    libc = ctypes.CDLL(None, use_errno=True)
    source_b = os.fsencode(source)
    target_b = os.fsencode(target)
    if sys.platform == "darwin":
        func = libc.renameatx_np
        func.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        func.restype = ctypes.c_int
        rc = func(-2, source_b, -2, target_b, 0x00000002)  # AT_FDCWD, RENAME_SWAP
    elif sys.platform.startswith("linux"):
        try:
            func = libc.renameat2
        except AttributeError as exc:
            raise OSError(errno.ENOTSUP, "atomic path exchange is unavailable") from exc
        func.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        func.restype = ctypes.c_int
        rc = func(-100, source_b, -100, target_b, 0x00000002)  # AT_FDCWD, RENAME_EXCHANGE
    else:
        raise OSError(errno.ENOTSUP, "atomic path exchange is unavailable")
    if rc != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def _atomic_write(
    target: Path,
    text: str,
    *,
    expected_digest: str | None = None,
    expect_absent: bool = False,
) -> None:
    if expect_absent and expected_digest is not None:
        raise ValueError("expect_absent and expected_digest are mutually exclusive")
    if not expect_absent and expected_digest is None:
        raise ValueError("an existing-target write requires expected_digest")
    created_dirs: list[Path] = []
    cursor = target.parent
    while not cursor.exists():
        created_dirs.append(cursor)
        cursor = cursor.parent
    tmp: Path | None = None
    committed = False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=target.parent,
        )
        tmp = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if expect_absent:
            try:
                # Hard-link creation is an atomic create-if-absent operation on
                # the same filesystem. It cannot overwrite a target that appears
                # after the initial scaffold read.
                os.link(tmp, target)
            except FileExistsError as exc:
                raise DigestPreconditionChanged(_target_digest(target)) from exc
            committed = True
            return
        if expected_digest is not None:
            actual_digest = _target_digest(target)
            if actual_digest != expected_digest:
                raise DigestPreconditionChanged(actual_digest)
        try:
            _atomic_exchange(tmp, target)
        except FileNotFoundError as exc:
            raise DigestPreconditionChanged(_target_digest(target)) from exc

        # The exchange is the commit point: tmp now contains the exact bytes
        # displaced from target. If they are not the reviewed bytes, put them
        # back atomically and report drift without losing the concurrent write.
        displaced_digest = _target_digest(tmp)
        if displaced_digest != expected_digest:
            candidate_digest = hashlib.sha256(text.encode()).hexdigest()
            _atomic_exchange(tmp, target)
            # If another writer changed target after our first exchange, that
            # newer content is now in tmp. Put the newer bytes back at target;
            # the older displaced bytes remain isolated until final cleanup.
            if _target_digest(tmp) != candidate_digest:
                _atomic_exchange(tmp, target)
            raise DigestPreconditionChanged(displaced_digest)
        committed = True
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        if not committed:
            for directory in created_dirs:
                try:
                    directory.rmdir()
                except OSError:
                    # Preserve directories another process populated or changed.
                    pass
