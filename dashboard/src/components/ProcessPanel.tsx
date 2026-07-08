// Selected-node detail panel (1A): tabs in plan vocabulary — Overview / Steps /
// I/O Data / Versions / Findings. Error section carries the exact error text,
// inline last-known-good + change count, and the top next debugging action.
import { useMemo, useState } from "react";
import type { WorkflowManifest } from "../types/manifest";
import { SessionTraceView } from "./SessionTraceView";
import { VersionsPanel } from "./VersionsPanel";

type Process = WorkflowManifest["processes"][number];
type WR = NonNullable<WorkflowManifest["workflow_runs"]>[number];

const TABS = ["Overview", "Steps", "I/O Data", "Versions", "Findings"] as const;

function CopyPath({ path }: { path: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      style={{ fontSize: 10, padding: "1px 6px" }}
      onClick={() => { navigator.clipboard.writeText(path); setCopied(true); setTimeout(() => setCopied(false), 1200); }}
      aria-label={`copy path ${path}`}
    >{copied ? "copied" : "copy"}</button>
  );
}

function nextDebuggingSteps(process: Process, run: ReturnType<typeof pickRun>): string[] {
  const steps: string[] = [];
  const err = run?.error?.message ?? "";
  const failIdx = run?.trace?.failing_step_index;
  const failStep = failIdx != null ? run?.trace?.steps?.[failIdx] : null;
  if (failStep) steps.push(`Inspect failing step ${failIdx! + 1} (${failStep.name}) — reproduce it in isolation`);
  const script = process.definition_refs.find((r) => r.kind === "script");
  if (script?.path) steps.push(`Open the script locally: ${script.path}`);
  const skill = process.definition_refs.find((r) => r.kind === "skill");
  if (skill?.path) steps.push(`Review the skill prompt: ${skill.path}`);
  if (/timeout/i.test(err)) steps.push("Timeout: check the slow external call (network/source availability) or raise the cron idle limit");
  if (run?.evidence.path) steps.push(`Open the raw run record locally: ${run.evidence.path}`);
  return steps.slice(0, 4);
}

function pickRun(process: Process, run: WR | null) {
  if (run) {
    const link = run.links.find((l) => l.process_id === process.process_id);
    if (link?.run_id) {
      const r = process.runs.find((x) => x.run_id === link.run_id);
      if (r) return r;
    }
  }
  return process.runs[0] ?? null;
}

export function ProcessPanel({ manifest, process, run }: {
  manifest: WorkflowManifest; process: Process; run: WR | null;
}) {
  const procRun = pickRun(process, run);
  const failed = procRun?.status === "error";
  const [tab, setTab] = useState<(typeof TABS)[number]>(failed && procRun?.trace ? "Steps" : "Overview");
  const wc = manifest.what_changed as any;
  const lkg = manifest.last_known_good as any;
  const nexts = useMemo(() => (failed ? nextDebuggingSteps(process, procRun) : []), [failed, process, procRun]);
  const procFindings = manifest.health_findings.filter((f) => f.process_id === process.process_id);

  return (
    <section style={{ border: `1px solid ${failed ? "var(--err)" : "var(--border)"}`, borderRadius: "var(--radius)", background: "var(--panel)", marginTop: 10 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, padding: "10px 14px 0" }}>
        <h2 style={{ margin: 0, fontSize: 15, color: failed ? "var(--err)" : "var(--accent)" }}>{process.name}</h2>
        <span className="mono" style={{ fontSize: 11, color: "var(--muted)" }}>
          {process.type} · {process.current_version ?? "unversioned"} ·{" "}
          {procRun?.started_at ? `run ${String(procRun.started_at).slice(0, 16).replace("T", " ")}` : "no runs"}
          {procRun && <> · evidence: {procRun.evidence.source}{procRun.evidence.legacy ? " (legacy)" : ""}</>}
        </span>
      </div>

      {failed && procRun?.error && (
        <div style={{ margin: "8px 14px", padding: "8px 12px", border: "1px solid var(--err)", borderRadius: "var(--radius)", background: "color-mix(in srgb, var(--err) 8%, transparent)" }}>
          <div className="mono" style={{ fontSize: 12, color: "var(--err)", wordBreak: "break-word" }}>{procRun.error.message}</div>
          <div className="mono" style={{ fontSize: 11, color: "var(--muted)", marginTop: 4 }}>
            {lkg
              ? <>last known good: {String(lkg.snapshot_ts).slice(0, 16).replace("T", " ")}{wc ? <> — {wc.change_count} change(s) since</> : null}</>
              : "no known-good baseline yet"}
          </div>
          {nexts[0] && (
            <div className="mono" style={{ fontSize: 12, marginTop: 6, color: "var(--accent)" }}>
              → {nexts[0]}
            </div>
          )}
        </div>
      )}

      <div role="tablist" style={{ display: "flex", gap: 2, padding: "0 14px", borderBottom: "1px solid var(--border)" }}>
        {TABS.map((t) => (
          <button
            key={t} role="tab" aria-selected={tab === t}
            onClick={() => setTab(t)}
            style={{
              border: "none", borderBottom: tab === t ? "2px solid var(--accent)" : "2px solid transparent",
              borderRadius: 0, background: "transparent", color: tab === t ? "var(--accent)" : "var(--muted)",
              padding: "6px 10px",
            }}
          >{t}</button>
        ))}
      </div>

      <div style={{ padding: "10px 14px", fontSize: 13 }}>
        {tab === "Overview" && (
          <div className="mono" style={{ fontSize: 12, display: "grid", gridTemplateColumns: "140px 1fr", gap: "4px 10px" }}>
            <span style={{ color: "var(--muted)" }}>status</span><span>{process.status}</span>
            <span style={{ color: "var(--muted)" }}>schedule</span><span>{process.schedule ?? "—"} {process.next_run_at ? `(next ${String(process.next_run_at).slice(0, 16)})` : ""}</span>
            <span style={{ color: "var(--muted)" }}>runtime</span>
            <span>{(process.runtime as any)?.no_agent ? "no-agent script runner" : "agentic"} · toolsets: {((process.runtime as any)?.toolsets ?? []).join(", ") || "unknown"} · workdir: {(process.runtime as any)?.workdir ?? "unknown"}</span>
            <span style={{ color: "var(--muted)" }}>definitions</span>
            <span>
              {process.definition_refs.length === 0 && "none resolved"}
              {process.definition_refs.map((r, i) => (
                <div key={i} style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <code style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 480 }} title={r.path ?? undefined}>{r.path}</code>
                  {r.exists === false && <span style={{ color: "var(--warn)" }}>missing</span>}
                  {r.path && <CopyPath path={r.path} />}
                </div>
              ))}
            </span>
            <span style={{ color: "var(--muted)" }}>referenced skills</span>
            <span>{(process.referenced_skills ?? []).map((s) => `${s.name}${s.version ? ` v${s.version}` : ""}${s.exists === false ? " (missing)" : ""}`).join(", ") || "none"}</span>
            {nexts.length > 0 && (<>
              <span style={{ color: "var(--muted)" }}>next steps</span>
              <span>{nexts.map((n, i) => <div key={i}>{i + 1}. {n}</div>)}</span>
            </>)}
          </div>
        )}
        {tab === "Steps" && <SessionTraceView run={procRun} />}
        {tab === "I/O Data" && (
          <div className="mono" style={{ fontSize: 12 }}>
            {procRun && (procRun.io?.inputs?.length || procRun.io?.outputs?.length) ? (
              <>
                <div style={{ color: "var(--muted)" }}>declared by this run's record:</div>
                {(procRun.io?.inputs ?? []).map((a, i) => <div key={`i${i}`}>in&nbsp;&nbsp;<code>{a.path}</code></div>)}
                {(procRun.io?.outputs ?? []).map((a, i) => <div key={`o${i}`}>out <code>{a.path}</code></div>)}
              </>
            ) : (
              <div style={{ color: "var(--muted)" }}>
                no per-run I/O declared (legacy evidence). Workflow-level data nodes:
                {manifest.data_nodes.map((n) => (
                  <div key={n.node_id} style={{ color: "var(--text)" }}>
                    <code>{n.redacted ? "redacted — open locally" : n.path ?? n.label}</code> — {n.state}
                    {!n.redacted && n.path && <> <CopyPath path={n.path} /></>}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
        {tab === "Versions" && <VersionsPanel process={process} />}
        {tab === "Findings" && (
          <ul className="mono" style={{ fontSize: 12, margin: 0, paddingLeft: 18 }}>
            {procFindings.length === 0 && <li style={{ color: "var(--muted)" }}>none for this process</li>}
            {procFindings.map((f) => (
              <li key={f.finding_id} style={{ color: f.severity === "critical" ? "var(--err)" : f.severity === "warning" ? "var(--warn)" : "var(--muted)" }}>
                [{f.severity}] {f.message}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
