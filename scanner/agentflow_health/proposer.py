"""Propose workflow groupings from shared artifact paths (decision D8 — hybrid).

The scanner proposes; the user confirms by setting status: confirmed (or edits)
in .agentflow-health/workflows/<id>.json. Confirmed definitions are the source
of truth; proposals never auto-apply, and the scanner NEVER overwrites an
existing definition file — a rescan that would regroup differently simply
skips groupings already covered by (or colliding with) existing files.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .script_scanner import extract_paths, script_referenced_paths


def _slug(name: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in name.lower()).strip("-")[:48]


def process_path_signals(process: dict, scripts_dir: Path) -> set[str]:
    """Path strings referenced by a process (script text + cron prompt)."""
    signals: set[str] = set()
    job = process.get("_job") or {}
    signals |= extract_paths(job.get("prompt"))
    script = job.get("script")
    if script:
        signals |= script_referenced_paths(scripts_dir / script)
    return {p.replace("~", str(Path.home())) for p in signals}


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


def load_definitions(workflows_dir: Path) -> list[dict]:
    if not workflows_dir.is_dir():
        return []
    out = []
    for f in sorted(workflows_dir.glob("*.json")):
        try:
            out.append(json.loads(f.read_text()))
        except OSError as e:
            print(f"[agentflow-health] WARNING: unreadable workflow definition {f.name}: {e}", file=sys.stderr)
        except json.JSONDecodeError as e:
            # never skip silently — a definition with a comment or trailing comma
            # would otherwise just quietly fail to group
            print(f"[agentflow-health] WARNING: workflow definition {f.name} is not strict JSON "
                  f"and was ignored ({e.msg} at line {e.lineno})", file=sys.stderr)
    return out


def write_proposals(workflows_dir: Path, proposals: list[dict]) -> int:
    """Write proposals that don't collide with existing definitions. Never touch confirmed/edited files."""
    workflows_dir.mkdir(parents=True, exist_ok=True)
    existing = load_definitions(workflows_dir)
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
