// Failure-first auto-open (design decision 1A): opening a failed workflow
// pre-selects the failed process with its card open at the failing step,
// inline last-known-good + top next debugging step. Everything else collapsed.
import { useEffect, useMemo, useState } from "react";
import type { WorkflowManifest } from "../types/manifest";
import { PipelineGraph } from "./PipelineGraph";
import { ProcessPanel } from "./ProcessPanel";
import { SessionRows } from "./SessionRows";
import { VersionsPanel } from "./VersionsPanel";

const STATUS_COLOR: Record<string, string> = {
  error: "var(--err)", warning: "var(--warn)", unknown: "var(--muted)", ok: "var(--ok)",
};

function Disclosure({ title, children, defaultOpen = false }: {
  title: string; children: React.ReactNode; defaultOpen?: boolean;
}) {
  return (
    <details open={defaultOpen} style={{ border: "1px solid var(--border)", borderRadius: "var(--radius)", background: "var(--panel)", margin: "8px 0" }}>
      <summary className="mono" style={{ padding: "8px 12px", fontSize: 12, cursor: "pointer", color: "var(--accent)" }}>{title}</summary>
      <div style={{ padding: "4px 12px 12px" }}>{children}</div>
    </details>
  );
}

export function WorkflowDetail({ manifest }: { manifest: WorkflowManifest }) {
  const runs = manifest.workflow_runs ?? [];
  const [runIdx, setRunIdx] = useState(0);
  const run = runs[runIdx] ?? null;

  const failedProcessId = useMemo(
    () => manifest.processes.find((p) => p.status === "error")?.process_id ?? null,
    [manifest],
  );
  const [selectedProcess, setSelectedProcess] = useState<string | null>(null);

  // 1A: failed workflows land with the failed node pre-selected; healthy ones land unselected
  useEffect(() => {
    setRunIdx(0);
    setSelectedProcess(manifest.status === "error" ? failedProcessId : null);
  }, [manifest.workflow_id, manifest.status, failedProcessId]);

  const proc = manifest.processes.find((p) => p.process_id === selectedProcess) ?? null;
  const lastRunAt = manifest.processes.flatMap((p) => p.runs.map((r) => r.started_at)).filter(Boolean).sort().at(-1);
  const errorSessions = manifest.processes.flatMap((p) => p.runs.filter((r) => r.status === "error")).length;
  const totalSessions = manifest.processes.reduce((n, p) => n + p.runs.length, 0);
  const schedules = manifest.processes.map((p) => p.schedule).filter(Boolean);
  const findings = manifest.health_findings;

  return (
    <div>
      <header style={{ marginBottom: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <h1 style={{ fontSize: 20, margin: 0, color: "var(--accent)" }}>{manifest.name}</h1>
          <span className="mono" style={{
            fontSize: 11, color: STATUS_COLOR[manifest.status], border: `1px solid ${STATUS_COLOR[manifest.status]}`,
            borderRadius: 4, padding: "1px 7px",
          }}>{manifest.status.toUpperCase()}</span>
          {manifest.definition_status === "proposed" && (
            <span className="mono" style={{ fontSize: 11, color: "var(--warn)" }}>proposed — confirm in .agentflow-health/workflows/</span>
          )}
        </div>
        <div className="mono" style={{ fontSize: 12, color: "var(--muted)" }}>
          last run {lastRunAt ? String(lastRunAt).slice(0, 16).replace("T", " ") : "unknown"}
          {schedules.length > 0 && <> · {schedules.join(" · ")}</>}
        </div>
        {manifest.summary && <div style={{ fontSize: 13, color: "var(--muted)", maxWidth: 760 }}>{manifest.summary}</div>}
      </header>

      {runs.length > 0 && (
        <div className="mono" style={{ display: "flex", gap: 10, alignItems: "center", fontSize: 12, marginBottom: 8 }}>
          <button onClick={() => setRunIdx(Math.min(runIdx + 1, runs.length - 1))} disabled={runIdx >= runs.length - 1} aria-label="older run">◂</button>
          <span>
            Run of {run?.started_at ? String(run.started_at).slice(0, 16).replace("T", " ") : "unknown"}
            {runIdx === 0 && " (latest)"}
            {" — "}
            <span style={{ color: run?.status === "error" ? "var(--err)" : run?.status === "broken" ? "var(--warn)" : "var(--muted)" }}>
              {run?.status}
            </span>
          </span>
          <button onClick={() => setRunIdx(Math.max(runIdx - 1, 0))} disabled={runIdx <= 0} aria-label="newer run">▸</button>
          <span style={{ color: "var(--muted)" }}>{runIdx + 1}/{runs.length}</span>
        </div>
      )}

      <PipelineGraph manifest={manifest} run={run} selectedProcess={selectedProcess} onSelectProcess={setSelectedProcess} />

      {proc && <ProcessPanel manifest={manifest} process={proc} run={run} />}

      <Disclosure title={`▸ Sessions — errors + latest (${errorSessions} of ${totalSessions})`}>
        <SessionRows manifest={manifest} />
      </Disclosure>
      <Disclosure title={`▸ Versions${proc ? ` — ${proc.name}` : ""}`}>
        {proc
          ? <VersionsPanel process={proc} />
          : <span className="mono" style={{ fontSize: 12, color: "var(--muted)" }}>select a process node to see its version history</span>}
      </Disclosure>
      <Disclosure title={`▸ Findings (${findings.length})`} defaultOpen={manifest.status === "error" && findings.some((f) => f.severity === "critical")}>
        <ul className="mono" style={{ fontSize: 12, margin: 0, paddingLeft: 18 }}>
          {findings.length === 0 && <li style={{ color: "var(--muted)" }}>none</li>}
          {findings.map((f) => (
            <li key={f.finding_id} style={{ color: f.severity === "critical" ? "var(--err)" : f.severity === "warning" ? "var(--warn)" : "var(--muted)" }}>
              [{f.severity}] {f.message}{f.path && <> — <code>{f.path}</code></>}
            </li>
          ))}
        </ul>
      </Disclosure>
      <Disclosure title="▸ What changed since last known good">
        {manifest.what_changed ? (
          <div className="mono" style={{ fontSize: 12 }}>
            <div>{(manifest.what_changed as any).change_count} change(s) since {(manifest.what_changed as any).since}</div>
            <ul>
              {((manifest.what_changed as any).definition_changes ?? []).map((c: any, i: number) => (
                <li key={i}>{c.change}: <code>{c.path}</code></li>
              ))}
              {((manifest.what_changed as any).artifact_changes ?? []).map((c: any, i: number) => (
                <li key={`a${i}`}>{c.path ?? c.node_id}: {c.from} → {c.to}</li>
              ))}
            </ul>
          </div>
        ) : (
          <span className="mono" style={{ fontSize: 12, color: "var(--muted)" }}>
            no known-good baseline yet — the baseline is set by the first scan where this workflow is healthy
          </span>
        )}
      </Disclosure>
    </div>
  );
}
