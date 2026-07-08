// Session history (design decision C1): compact newest-first rows,
// default filter errors + latest, one click to all.
import { useState } from "react";
import type { WorkflowManifest } from "../types/manifest";

export function SessionRows({ manifest }: { manifest: WorkflowManifest }) {
  const [showAll, setShowAll] = useState(false);
  const all = manifest.processes
    .flatMap((p) => p.runs.map((r) => ({ ...r, processName: p.name })))
    .sort((a, b) => String(b.started_at ?? "").localeCompare(String(a.started_at ?? "")));
  const filtered = showAll ? all : all.filter((r, i) => r.status === "error" || i === 0);

  return (
    <div className="mono" style={{ fontSize: 12 }}>
      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <thead>
          <tr style={{ color: "var(--muted)", textAlign: "left" }}>
            <th style={{ padding: "2px 8px" }}>started</th>
            <th style={{ padding: "2px 8px" }}>process</th>
            <th style={{ padding: "2px 8px" }}>status</th>
            <th style={{ padding: "2px 8px" }}>steps</th>
            <th style={{ padding: "2px 8px" }}>evidence</th>
            <th style={{ padding: "2px 8px" }}>error</th>
          </tr>
        </thead>
        <tbody>
          {filtered.map((r) => (
            <tr key={r.run_id} style={{ borderTop: "1px solid var(--border)" }}>
              <td style={{ padding: "3px 8px", whiteSpace: "nowrap" }}>{String(r.started_at ?? "unknown").slice(0, 16).replace("T", " ")}</td>
              <td style={{ padding: "3px 8px", maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.processName}</td>
              <td style={{ padding: "3px 8px", color: r.status === "error" ? "var(--err)" : r.status === "ok" ? "var(--ok)" : "var(--muted)" }}>{r.status}</td>
              <td style={{ padding: "3px 8px" }}>{r.trace?.steps?.length ?? "—"}</td>
              <td style={{ padding: "3px 8px", color: "var(--muted)" }}>{r.evidence.source}{r.evidence.legacy ? " (legacy)" : ""}</td>
              <td style={{ padding: "3px 8px", color: "var(--err)", maxWidth: 340, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={r.error?.message}>
                {r.error?.message ?? ""}
              </td>
            </tr>
          ))}
          {filtered.length === 0 && (
            <tr><td colSpan={6} style={{ padding: 8, color: "var(--muted)" }}>no run history found — this workflow exists, but no evidence proves it has run</td></tr>
          )}
        </tbody>
      </table>
      {all.length > filtered.length && (
        <button style={{ marginTop: 6 }} onClick={() => setShowAll(true)}>show all {all.length} runs</button>
      )}
      {showAll && <button style={{ marginTop: 6 }} onClick={() => setShowAll(false)}>show errors + latest only</button>}
    </div>
  );
}
