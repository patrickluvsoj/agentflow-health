"""Build WorkflowRuns (decision E2).

Anchor rule: a WorkflowRun is one run of the workflow's anchor process —
default the terminal process in the edge graph; if the terminal has never run,
the latest-in-chain process that has runs. Upstream ProcessRuns attach as the
most recent prior run per definition edge. v0 lineage = definition edges +
time-ordering. Links backed by a conforming run record whose declared outputs
match the edge's data node are `linked`; time-order-only links are `assumed`
(rendered dashed — never presented as fact).
"""
from __future__ import annotations

from typing import Any


def _upstream_map(edges: list[dict], processes: set[str]) -> dict[str, set[str]]:
    """process_id -> set of upstream process_ids, hopping over data nodes."""
    producers: dict[str, set[str]] = {}  # data node -> producing processes
    for e in edges:
        if e.get("direction_status") == "unresolved":
            continue
        if e["from"] in processes:
            producers.setdefault(e["to"], set()).add(e["from"])
    upstream: dict[str, set[str]] = {p: set() for p in processes}
    for e in edges:
        if e.get("direction_status") == "unresolved":
            continue
        if e["to"] in processes:
            src = e["from"]
            if src in processes:
                upstream[e["to"]].add(src)
            else:
                upstream[e["to"]] |= producers.get(src, set())
    return upstream


def _downstream_map(edges: list[dict], processes: set[str]) -> dict[str, set[str]]:
    """process_id -> set of downstream process_ids, hopping over data nodes."""
    consumers: dict[str, set[str]] = {}
    for edge in edges:
        if edge.get("direction_status") == "unresolved":
            continue
        if edge.get("to") in processes and edge.get("from") not in processes:
            consumers.setdefault(edge["from"], set()).add(edge["to"])
    downstream: dict[str, set[str]] = {process_id: set() for process_id in processes}
    for edge in edges:
        source = edge.get("from")
        target = edge.get("to")
        if edge.get("direction_status") == "unresolved" or source not in processes or not isinstance(target, str):
            continue
        if target in processes:
            downstream[source].add(target)
        else:
            downstream[source] |= consumers.get(target, set())
    return downstream


def _chain_order(upstream: dict[str, set[str]]) -> list[str]:
    """Topological-ish order (graphs are tiny; simple Kahn)."""
    order, ready = [], [p for p, ups in upstream.items() if not ups]
    remaining = {p: set(ups) for p, ups in upstream.items()}
    for p in ready:
        remaining.pop(p, None)
    while ready:
        node = ready.pop(0)
        order.append(node)
        for p, ups in list(remaining.items()):
            ups.discard(node)
            if not ups:
                ready.append(p)
                remaining.pop(p)
    order.extend(remaining.keys())  # cycles: append arbitrarily, never crash
    return order


def pick_anchor(processes: list[dict], edges: list[dict], declared_anchor: str | None) -> str | None:
    ids = {p["process_id"] for p in processes}
    by_id = {p["process_id"]: p for p in processes}
    if declared_anchor and declared_anchor in ids:
        proc = by_id[declared_anchor]
        if proc.get("type") != "stage" or proc.get("role") != "monitor":
            return declared_anchor
    upstream = _upstream_map(edges, ids)
    order = _chain_order(upstream)
    has_runs = {p["process_id"] for p in processes if p.get("runs")}
    # terminal-first: walk the chain from the end, prefer a process with runs.
    # Declared stages are only anchors when explicitly named above.
    for pid in reversed(order):
        if by_id.get(pid, {}).get("type") == "stage":
            continue
        if pid in has_runs:
            return pid
    for pid in reversed(order):
        if by_id.get(pid, {}).get("type") != "stage":
            return pid
    return None


def _run_sort_key(run: dict) -> str:
    return run.get("started_at") or ""


def _outputs_match(upstream_run: dict, edges: list[dict], up_id: str, data_nodes: dict[str, dict]) -> bool:
    """A `linked` edge needs a conforming record whose declared outputs cover the edge's data node."""
    if upstream_run.get("evidence", {}).get("source") != "run_record":
        return False
    declared = {o.get("path") for o in upstream_run.get("io", {}).get("outputs", [])}
    declared.update(
        artifact.get("path")
        for artifact in upstream_run.get("artifacts", [])
        if isinstance(artifact, dict)
    )
    for e in edges:
        if e.get("direction_status") == "unresolved":
            continue
        if e["from"] == up_id and e["to"] in data_nodes:
            node_path = data_nodes[e["to"]].get("path")
            if node_path and node_path in declared:
                return True
    return False


def build_workflow_runs(workflow_id: str, processes: list[dict], edges: list[dict],
                        data_nodes: list[dict], declared_anchor: str | None) -> tuple[list[dict], str | None]:
    ids = {p["process_id"] for p in processes}
    by_id = {p["process_id"]: p for p in processes}
    node_map = {n["node_id"]: n for n in data_nodes}
    anchor = pick_anchor(processes, edges, declared_anchor)
    if anchor is None or not by_id.get(anchor, {}).get("runs"):
        return [], anchor

    upstream = _upstream_map(edges, ids)
    downstream = _downstream_map(edges, ids)
    runs_out: list[dict] = []
    anchor_runs = sorted(by_id[anchor]["runs"], key=_run_sort_key)
    for a_run in anchor_runs:
        links = [{"process_id": anchor, "run_id": a_run["run_id"], "link": "anchor"}]
        status = a_run["status"] if a_run["status"] in ("ok", "error") else "unknown"
        # attach the most recent prior run per upstream process (transitively)
        seen = {anchor}
        frontier = list(upstream.get(anchor, ()))
        while frontier:
            up_id = frontier.pop(0)
            if up_id in seen or up_id not in by_id:
                continue
            seen.add(up_id)
            frontier.extend(upstream.get(up_id, ()))
            candidates = [r for r in by_id[up_id].get("runs", [])
                          if (_run_sort_key(r) or "0") <= (_run_sort_key(a_run) or "9")]
            if not candidates and by_id[up_id].get("runs"):
                candidates = by_id[up_id]["runs"]  # undated runs: attach best-effort
            if candidates:
                up_run = max(candidates, key=_run_sort_key)
                link = "linked" if _outputs_match(up_run, edges, up_id, node_map) else "assumed"
                links.append({"process_id": up_id, "run_id": up_run["run_id"], "link": link})
                if up_run["status"] == "error" and status != "error":
                    status = "broken"
            else:
                links.append({"process_id": up_id, "run_id": None, "link": "missing"})
        # Only actual solid descendants can make a successful anchor look
        # incomplete. Disconnected, unresolved, and monitor stages are
        # observational and never become implicit blockers.
        descendants: set[str] = set()
        downstream_frontier = list(downstream.get(anchor, ()))
        while downstream_frontier:
            process_id = downstream_frontier.pop(0)
            if process_id in descendants:
                continue
            descendants.add(process_id)
            downstream_frontier.extend(downstream.get(process_id, ()))
        downstream_never = [
            process_id for process_id in descendants
            if not by_id[process_id].get("runs") and by_id[process_id].get("role") != "monitor"
        ]
        if status == "ok" and downstream_never:
            status = "in_progress"
        runs_out.append({
            "workflow_run_id": f"{workflow_id}-wr-{a_run['run_id']}",
            "anchor_process_id": anchor,
            "anchor_run_id": a_run["run_id"],
            "status": status,
            "started_at": a_run.get("started_at"),
            "ended_at": a_run.get("ended_at"),
            "links": links,
        })
    runs_out.sort(key=lambda r: r.get("started_at") or "", reverse=True)
    return runs_out, anchor
