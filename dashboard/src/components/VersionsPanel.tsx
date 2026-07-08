// Version history (decisions D10 + D13): hash-versions + diffs immediately;
// "Summarize changes" generates the AI explanation on demand and persists it.
// Pre-generation state shows the real diff stat — never fake summary text.
import { useState } from "react";
import { triggerSummarize } from "../api";
import type { WorkflowManifest } from "../types/manifest";

type Process = WorkflowManifest["processes"][number];

export function VersionsPanel({ process }: { process: Process }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, { summary?: string; error?: string; model?: string }>>({});

  const records = process.versions ?? [];
  if (records.length === 0) {
    return <span className="mono" style={{ fontSize: 12, color: "var(--muted)" }}>no version history yet — records appear when definitions change between scans</span>;
  }
  const summarize = async (version: string) => {
    setBusy(version);
    const res = await triggerSummarize(process.process_id, version);
    setResults((r) => ({ ...r, [version]: res }));
    setBusy(null);
  };

  return (
    <div className="mono" style={{ fontSize: 12 }}>
      {records.length === 1 && !records[0].diff && (
        <div style={{ color: "var(--muted)", marginBottom: 6 }}>v1 (current) — history builds up as definitions change</div>
      )}
      {records.map((v) => {
        const live = results[v.version];
        const summary = live?.summary ?? v.ai_summary;
        const model = live?.model ?? v.ai_model;
        return (
          <div key={v.version} style={{ borderTop: "1px solid var(--border)", padding: "6px 0" }}>
            <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <span style={{ color: "var(--accent)" }}>{v.semver_label ? `${v.semver_label} (${v.version})` : v.version}</span>
              <span style={{ color: "var(--muted)" }}>{String(v.detected_at).slice(0, 16).replace("T", " ")}</span>
              {v.diff_stat && <span style={{ color: "var(--muted)" }}>{v.diff_stat}</span>}
              {v.diff && !summary && (
                <button disabled={busy === v.version} onClick={() => summarize(v.version)}>
                  {busy === v.version ? "summarizing…" : "Summarize changes"}
                </button>
              )}
            </div>
            {summary && (
              <div style={{ color: "var(--text)", marginTop: 4 }}>
                {summary}
                <span style={{ color: "var(--muted)" }}> — {model ?? "ai"}{(live as any)?.semver_bump ? ` · suggests ${(live as any).semver_bump} bump` : v.ai_semver_suggestion ? ` · suggests ${v.ai_semver_suggestion} bump` : ""}</span>
              </div>
            )}
            {live?.error && (
              <div style={{ color: "var(--warn)", marginTop: 4 }}>
                summary failed: {live.error} <button onClick={() => summarize(v.version)}>retry</button>
              </div>
            )}
            {v.diff && (
              <details style={{ marginTop: 4 }}>
                <summary style={{ cursor: "pointer", color: "var(--muted)" }}>diff</summary>
                <pre style={{ whiteSpace: "pre-wrap", fontSize: 11, background: "var(--bg)", padding: 8, borderRadius: 4, maxHeight: 240, overflow: "auto" }}>{v.diff}</pre>
              </details>
            )}
          </div>
        );
      })}
    </div>
  );
}
