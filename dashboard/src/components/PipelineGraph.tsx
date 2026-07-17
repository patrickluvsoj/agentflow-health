// Pipeline graph (design decisions A1 + B1 + 7A):
// layered left-to-right dagre layout; shape from the WorkflowDefinition — identical
// across runs; statuses scoped to the selected WorkflowRun; failed node auto-centered;
// topological keyboard nav (arrows, Enter, E = jump to failure).
import { ReactFlow, useReactFlow, ReactFlowProvider, type Edge, type Node } from "@xyflow/react";
import dagre from "dagre";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { WorkflowManifest } from "../types/manifest";
import { DataNode, ProcessNode } from "./nodes";

type WR = NonNullable<WorkflowManifest["workflow_runs"]>[number];
const nodeTypes = { process: ProcessNode, data: DataNode };

function layout(nodes: Node[], edges: Edge[]): Node[] {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "LR", nodesep: 36, ranksep: 56 });
  g.setDefaultEdgeLabel(() => ({}));
  for (const n of nodes) g.setNode(n.id, { width: n.type === "process" ? 210 : 150, height: n.type === "process" ? 78 : 50 });
  for (const e of edges) g.setEdge(e.source, e.target);
  dagre.layout(g);
  return nodes.map((n) => {
    const pos = g.node(n.id);
    return { ...n, position: { x: pos.x - pos.width / 2, y: pos.y - pos.height / 2 } };
  });
}

function runStatusFor(processId: string, run: WR | null, manifest: WorkflowManifest): string {
  const proc = manifest.processes.find((p) => p.process_id === processId);
  if (!proc) return "unknown";
  if (!proc.runs.length) return "never_run";
  if (run) {
    const link = run.links.find((l) => l.process_id === processId);
    if (link?.run_id) {
      const r = proc.runs.find((x) => x.run_id === link.run_id);
      if (r) return r.status;
    }
    if (link?.link === "missing") return "never_run";
  }
  return proc.status;
}

function GraphInner({ manifest, run, selectedProcess, onSelectProcess }: {
  manifest: WorkflowManifest;
  run: WR | null;
  selectedProcess: string | null;
  onSelectProcess: (id: string) => void;
}) {
  const [focused, setFocused] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const { setCenter, getNode } = useReactFlow();

  const { nodes, edges } = useMemo(() => {
    const ns: Node[] = [];
    for (const p of manifest.processes) {
      const status = runStatusFor(p.process_id, run, manifest);
      const link = run?.links.find((l) => l.process_id === p.process_id)?.link ?? null;
      ns.push({
        id: p.process_id, type: "process", position: { x: 0, y: 0 },
        data: {
          name: p.name, ptype: p.type, status, version: p.current_version ?? null,
          link, neverRun: !p.runs.length, nextRunAt: p.next_run_at ?? null,
          selected: selectedProcess === p.process_id, focused: focused === p.process_id,
        },
      });
    }
    for (const d of manifest.data_nodes) {
      ns.push({
        id: d.node_id, type: "data", position: { x: 0, y: 0 },
        data: {
          label: d.label, state: d.state, external: d.kind === "external",
          redacted: d.redacted ?? false, path: d.path ?? null, focused: focused === d.node_id,
        },
      });
    }
    const es: Edge[] = manifest.edges.map((e, i) => {
      const targetProc = manifest.processes.find((p) => p.process_id === e.to);
      const assumed = run?.links.find((l) => l.process_id === e.from || l.process_id === e.to)?.link === "assumed";
      const starved = targetProc && !targetProc.runs.length;
      return {
        id: `e${i}`, source: e.from, target: e.to,
        style: {
          stroke: "var(--border)", strokeWidth: 1.5,
          strokeDasharray: assumed || starved ? "6 4" : undefined,
        },
        animated: false,
      };
    });
    return { nodes: layout(ns, es), edges: es };
  }, [manifest, run, selectedProcess, focused]);

  // A1: auto-center the failed node on load
  useEffect(() => {
    const failed = manifest.processes.find((p) => runStatusFor(p.process_id, run, manifest) === "error");
    const target = failed?.process_id ?? manifest.processes[0]?.process_id;
    if (!target) return;
    const t = window.setTimeout(() => {
      const n = getNode(target);
      if (n) setCenter(n.position.x + 105, n.position.y + 40, { zoom: 1, duration: 300 });
    }, 60);
    return () => window.clearTimeout(t);
    // re-center only when the workflow or run changes, not on selection
  }, [manifest.workflow_id, run?.workflow_run_id]); // eslint-disable-line react-hooks/exhaustive-deps

  const describeNode = useCallback((id: string): string => {
    const process = manifest.processes.find((candidate) => candidate.process_id === id);
    if (process) {
      const status = runStatusFor(process.process_id, run, manifest);
      const link = run?.links.find((candidate) => candidate.process_id === id)?.link ?? "no run link";
      return `${process.name}, status ${status}, ${link}`;
    }
    const dataNode = manifest.data_nodes.find((candidate) => candidate.node_id === id);
    return dataNode ? `${dataNode.label}, data state ${dataNode.state}` : id;
  }, [manifest, run]);

  // 7A: topological keyboard navigation
  const onKeyDown = useCallback((e: React.KeyboardEvent) => {
    const ids = [...manifest.processes.map((p) => p.process_id), ...manifest.data_nodes.map((d) => d.node_id)];
    if (!ids.length) return;
    const cur = focused ?? selectedProcess ?? ids[0];
    const downstream = manifest.edges.filter((x) => x.from === cur).map((x) => x.to);
    const upstream = manifest.edges.filter((x) => x.to === cur).map((x) => x.from);
    const siblings = ids;
    let next: string | null = null;
    if (e.key === "ArrowRight") next = downstream[0] ?? null;
    else if (e.key === "ArrowLeft") next = upstream[0] ?? null;
    else if (e.key === "ArrowDown") next = siblings[(siblings.indexOf(cur) + 1) % siblings.length];
    else if (e.key === "ArrowUp") next = siblings[(siblings.indexOf(cur) - 1 + siblings.length) % siblings.length];
    else if (e.key.toLowerCase() === "e") {
      const failed = manifest.processes.find((p) => runStatusFor(p.process_id, run, manifest) === "error");
      next = failed?.process_id ?? null;
    } else if (e.key === "Enter") {
      if (manifest.processes.some((p) => p.process_id === cur)) {
        onSelectProcess(cur);
        setAnnouncement(`Selected: ${describeNode(cur)}`);
      }
      return;
    } else return;
    if (next) {
      e.preventDefault();
      setFocused(next);
      setAnnouncement(`Focused: ${describeNode(next)}`);
      const n = getNode(next);
      if (n) setCenter(n.position.x + 100, n.position.y + 40, { zoom: 1, duration: 150 });
    }
  }, [focused, selectedProcess, manifest, run, getNode, setCenter, onSelectProcess, describeNode]);

  return (
    <div
      role="group"
      tabIndex={0}
      onKeyDown={onKeyDown}
      aria-activedescendant={focused ? `graph-node-${focused}` : undefined}
      aria-label="pipeline graph — arrow keys to navigate, Enter to open, E to jump to failure"
      style={{ height: 150, border: "1px solid var(--border)", borderRadius: "var(--radius)", background: "var(--panel)" }}
    >
      <span className="sr-only" aria-live="polite">{announcement}</span>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodeClick={(_, n) => {
          if (n.type === "process") {
            onSelectProcess(n.id);
            setAnnouncement(`Selected: ${describeNode(n.id)}`);
          } else {
            setAnnouncement(`Focused: ${describeNode(n.id)}`);
          }
          setFocused(n.id);
        }}
        panOnScroll
        zoomOnScroll={false}
        proOptions={{ hideAttribution: true }}
        minZoom={0.5}
        maxZoom={1.4}
        nodesDraggable={false}
        nodesConnectable={false}
        colorMode="dark"
      />
    </div>
  );
}

export function PipelineGraph(props: Parameters<typeof GraphInner>[0]) {
  return (
    <ReactFlowProvider>
      <GraphInner {...props} />
    </ReactFlowProvider>
  );
}
