// Workflow list — rollup precedence + section order per design decision 2A:
// Errors, Warnings, Unknown/Never-run, Healthy, collapsed Proposed at bottom.
import { useState } from "react";
import type { IndexWorkflow, ScanIndex } from "../api";

const STATUS_COLOR: Record<string, string> = {
  error: "var(--err)", warning: "var(--warn)", unknown: "var(--muted)", ok: "var(--ok)",
};

function Row({ w, selected, onSelect }: { w: IndexWorkflow; selected: boolean; onSelect: (id: string) => void }) {
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onSelect(w.workflow_id)}
      onKeyDown={(e) => e.key === "Enter" && onSelect(w.workflow_id)}
      style={{
        padding: "8px 10px",
        minHeight: 40,
        borderRadius: "var(--radius)",
        cursor: "pointer",
        background: selected ? "var(--panel-2)" : "transparent",
        borderLeft: selected ? "2px solid var(--accent)" : "2px solid transparent",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
        <span style={{ fontSize: 13, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={w.name}>
          {w.name}
        </span>
        <span className="mono" style={{ fontSize: 10, color: STATUS_COLOR[w.status], border: `1px solid ${STATUS_COLOR[w.status]}`, borderRadius: 4, padding: "0 5px", alignSelf: "center", flexShrink: 0 }}>
          {w.status.toUpperCase()}
        </span>
      </div>
      <div className="mono" style={{ fontSize: 11, color: "var(--muted)", display: "flex", gap: 8 }}>
        {w.definition_status === "single" && <span>single</span>}
        {w.failing_process && <span style={{ color: "var(--err)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{w.failing_process}</span>}
        {w.missing_artifacts > 0 && <span style={{ color: "var(--warn)" }}>{w.missing_artifacts} missing</span>}
        {w.last_run_at && <span>{w.last_run_at.slice(0, 16).replace("T", " ")}</span>}
      </div>
    </div>
  );
}

function Group({ title, color, items, selected, onSelect, defaultOpen = true }: {
  title: string; color: string; items: IndexWorkflow[]; selected: string | null;
  onSelect: (id: string) => void; defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  if (items.length === 0) return null;
  return (
    <div style={{ marginBottom: 4 }}>
      <div
        role="button" tabIndex={0} onClick={() => setOpen(!open)}
        onKeyDown={(e) => e.key === "Enter" && setOpen(!open)}
        className="mono"
        style={{ fontSize: 11, color, padding: "6px 10px", cursor: "pointer", letterSpacing: "0.06em" }}
      >
        {open ? "▾" : "▸"} {title} ({items.length})
      </div>
      {open && items.map((w) => (
        <Row key={w.workflow_id} w={w} selected={selected === w.workflow_id} onSelect={onSelect} />
      ))}
    </div>
  );
}

export function Sidebar({ index, selected, onSelect }: {
  index: ScanIndex; selected: string | null; onSelect: (id: string) => void;
}) {
  const ws = index.workflows;
  const proposed = ws.filter((w) => w.definition_status === "proposed");
  const rest = ws.filter((w) => w.definition_status !== "proposed");
  const by = (s: string) => rest.filter((w) => w.status === s);
  return (
    <nav style={{ width: 300, flexShrink: 0, borderRight: "1px solid var(--border)", background: "var(--panel)", overflowY: "auto", padding: "10px 6px" }}>
      <div style={{ padding: "4px 10px 12px", borderBottom: "1px solid var(--border)", marginBottom: 8 }}>
        <div style={{ color: "var(--accent)", fontWeight: 600, fontSize: 14 }}>Hermes Agentic Workflow Debugger</div>
        <div className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>WORKFLOWS</div>
      </div>
      <Group title="ERRORS" color="var(--err)" items={by("error")} selected={selected} onSelect={onSelect} />
      <Group title="WARNINGS" color="var(--warn)" items={by("warning")} selected={selected} onSelect={onSelect} />
      <Group title="UNKNOWN / NEVER RUN" color="var(--muted)" items={by("unknown")} selected={selected} onSelect={onSelect} />
      <Group title="HEALTHY" color="var(--ok)" items={by("ok")} selected={selected} onSelect={onSelect} defaultOpen={false} />
      <Group title="PROPOSED" color="var(--accent)" items={proposed} selected={selected} onSelect={onSelect} defaultOpen={false} />
    </nav>
  );
}
