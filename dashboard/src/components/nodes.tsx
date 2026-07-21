// Node anatomy per design decision 6A: type glyph + text chip (never icon-only),
// dog-eared data nodes, dashed external/never-run treatment, single glow on failure.
import { Handle, Position, type NodeProps } from "@xyflow/react";

export const TYPE_CHIP: Record<string, string> = { cron: "⏱ CRON", skill: "◈ SKILL", script: "⌘ SCRIPT" };

const STATUS_BORDER: Record<string, string> = {
  error: "var(--err)", warning: "var(--warn)", ok: "var(--ok)",
  unknown: "var(--border)", never_run: "var(--border)",
};

export interface ProcessNodeData {
  name: string;
  ptype: string;
  status: string;          // run-scoped status for the selected WorkflowRun
  version: string | null;
  link: string | null;     // anchor | linked | assumed | missing | null
  neverRun: boolean;
  nextRunAt: string | null;
  selected: boolean;
  focused: boolean;
  [key: string]: unknown;
}

export function ProcessNode({ data, id }: NodeProps) {
  const d = data as ProcessNodeData;
  const failed = d.status === "error";
  return (
    <div
      id={`graph-node-${id}`}
      style={{
        width: 200,
        borderRadius: "var(--radius)",
        border: `2px ${d.neverRun ? "dashed" : "solid"} ${STATUS_BORDER[d.status] ?? "var(--border)"}`,
        background: "var(--panel-2)",
        padding: "8px 10px",
        boxShadow: failed ? "0 0 18px var(--glow), 0 0 4px var(--err)" : "none",
        outline: d.selected ? "1px solid var(--accent)" : d.focused ? "2px solid var(--warn)" : "none",
        opacity: d.neverRun ? 0.75 : 1,
      }}
    >
      <Handle type="target" position={Position.Left} style={{ opacity: 0 }} />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span className="mono" style={{ fontSize: 10, color: failed ? "var(--err)" : "var(--muted)", border: "1px solid var(--border)", borderRadius: 4, padding: "0 4px" }}>
          {TYPE_CHIP[d.ptype] ?? d.ptype.toUpperCase()}
        </span>
        {d.version && (
          <span className="mono" style={{ fontSize: 10, color: "var(--accent)", border: "1px solid var(--border)", borderRadius: 4, padding: "0 4px" }}>
            {d.version}
          </span>
        )}
      </div>
      <div style={{ fontSize: 13, marginTop: 4, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={d.name}>
        {d.name}
      </div>
      <div className="mono" style={{ fontSize: 10, color: STATUS_BORDER[d.status] ?? "var(--muted)" }}>
        {d.neverRun ? `never run${d.nextRunAt ? ` — next ${d.nextRunAt.slice(0, 10)}` : ""}` : d.status}
        {d.link === "assumed" && <span style={{ color: "var(--muted)" }} title="link inferred from time order, not declared"> · assumed</span>}
      </div>
      <Handle type="source" position={Position.Right} style={{ opacity: 0 }} />
    </div>
  );
}

const DATA_STATE_COLOR: Record<string, string> = {
  exists: "var(--ok)", missing: "var(--warn)", stale: "var(--warn)",
  unverified: "var(--muted)", unknown: "var(--muted)",
};
const DATA_STATE_LABEL: Record<string, string> = {
  exists: "✓ exists", missing: "missing", stale: "stale", unverified: "unverified", unknown: "unknown",
};

export interface DataNodeData {
  label: string;
  state: string;
  external: boolean;
  redacted: boolean;
  path: string | null;
  focused: boolean;
  [key: string]: unknown;
}

export function DataNode({ data, id }: NodeProps) {
  const d = data as DataNodeData;
  return (
    <div
      id={`graph-node-${id}`}
      title={d.redacted ? "redacted — open locally" : d.path ?? d.label}
      style={{
        width: 140,
        background: "var(--panel)",
        border: `1.5px ${d.external ? "dashed" : "solid"} var(--border)`,
        padding: "6px 8px",
        fontSize: 11,
        clipPath: "polygon(0 0, calc(100% - 12px) 0, 100% 12px, 100% 100%, 0 100%)",
        outline: d.focused ? "2px solid var(--warn)" : "none",
      }}
    >
      <Handle type="target" position={Position.Left} style={{ opacity: 0 }} />
      <div className="mono" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "var(--accent)" }}>
        {d.label}
      </div>
      <div className="mono" style={{ fontSize: 10, color: DATA_STATE_COLOR[d.state] ?? "var(--muted)" }}>
        {d.external ? `${DATA_STATE_LABEL[d.state]} · external` : DATA_STATE_LABEL[d.state] ?? d.state}
        {d.redacted && " · redacted"}
      </div>
      <Handle type="source" position={Position.Right} style={{ opacity: 0 }} />
    </div>
  );
}
