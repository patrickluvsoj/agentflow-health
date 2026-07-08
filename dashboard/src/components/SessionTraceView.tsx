// Step list with the failing step highlighted; redacted steps keep position,
// tool name, and duration — content shows "redacted — open locally" (structure-
// preserving redaction). Raw evidence is linked by local path, never embedded.
import type { WorkflowManifest } from "../types/manifest";

type ProcessRun = WorkflowManifest["processes"][number]["runs"][number];

export function SessionTraceView({ run }: { run: ProcessRun | null }) {
  if (!run) return <span className="mono" style={{ fontSize: 12, color: "var(--muted)" }}>no run selected</span>;
  const trace = run.trace;
  if (!trace?.steps?.length) {
    return (
      <div className="mono" style={{ fontSize: 12, color: "var(--muted)" }}>
        no step trace for this run (evidence: {run.evidence.source}
        {run.evidence.legacy ? ", legacy" : ""}) —{" "}
        {run.evidence.path ? <>open locally: <code>{run.evidence.path}</code></> : "no raw record path"}
        {run.error?.message && (
          <div style={{ color: "var(--err)", marginTop: 6, wordBreak: "break-word" }}>{run.error.message}</div>
        )}
      </div>
    );
  }
  const failing = trace.failing_step_index;
  return (
    <div className="mono" style={{ fontSize: 12 }}>
      {(trace.badges ?? []).length > 0 && (
        <div style={{ marginBottom: 6 }}>
          {trace.badges!.map((b) => (
            <span key={b} style={{ border: "1px solid var(--border)", borderRadius: 4, padding: "1px 6px", marginRight: 6, color: "var(--accent)", fontSize: 10 }}>
              used {b}
            </span>
          ))}
        </div>
      )}
      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <tbody>
          {trace.steps!.map((s) => {
            const isFail = s.index === failing;
            return (
              <tr key={s.index} style={{ background: isFail ? "color-mix(in srgb, var(--err) 12%, transparent)" : "transparent" }}>
                <td style={{ padding: "3px 8px", color: "var(--muted)", width: 30, verticalAlign: "top" }}>{s.index + 1}</td>
                <td style={{ padding: "3px 8px", width: 22, verticalAlign: "top" }}>
                  {s.status === "error" ? <span style={{ color: "var(--err)" }}>✕</span>
                    : s.status === "ok" ? <span style={{ color: "var(--ok)" }}>✓</span>
                    : <span style={{ color: "var(--muted)" }}>○</span>}
                </td>
                <td style={{ padding: "3px 8px", color: isFail ? "var(--err)" : "var(--text)", verticalAlign: "top", whiteSpace: "nowrap" }}>{s.name}</td>
                <td style={{ padding: "3px 8px", color: s.redacted ? "var(--warn)" : "var(--muted)", wordBreak: "break-word" }}>
                  {s.redacted ? "redacted — open locally" : s.detail ?? ""}
                </td>
                <td style={{ padding: "3px 8px", color: "var(--muted)", width: 60, textAlign: "right", verticalAlign: "top" }}>
                  {s.duration_s != null ? `${s.duration_s}s` : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div style={{ color: "var(--muted)", marginTop: 6 }}>
        {trace.model && <>model {trace.model} · </>}
        {trace.message_count != null && <>{trace.message_count} messages · </>}
        {run.evidence.path && <>open raw locally: <code>{run.evidence.path}</code></>}
      </div>
    </div>
  );
}
