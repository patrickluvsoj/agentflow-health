import { useState, type ReactNode } from "react";
import type { WorkflowManifest } from "../types/manifest";
import {
  formatTime,
  runStatusForEvidence,
  type ProcessEvidence,
  type SelectionTuple,
  type WorkflowRunRowModel,
} from "../workflowRuns";

const STATUS_LABEL: Record<string, string> = {
  ok: "OK",
  error: "ERROR",
  warning: "WARNING",
  unknown: "UNKNOWN",
  never_run: "NEVER RUN",
  running: "RUNNING",
  in_progress: "IN PROGRESS",
  broken: "BROKEN",
  missing: "MISSING",
};

export function InteractiveRow({
  children,
  selected,
  className = "",
  onActivate,
  ariaLabel,
  expanded,
  testId,
  dataGated,
  ariaCurrent,
}: {
  children: ReactNode;
  selected?: boolean;
  className?: string;
  onActivate: () => void;
  ariaLabel: string;
  expanded?: boolean;
  testId?: string;
  dataGated?: boolean;
  ariaCurrent?: "page" | "true";
}) {
  return (
    <button
      type="button"
      aria-label={ariaLabel}
      aria-expanded={expanded}
      aria-current={ariaCurrent}
      data-testid={testId}
      data-gated={dataGated ? "true" : undefined}
      onClick={onActivate}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " " || event.key === "Space" || event.key === "Spacebar") {
          event.preventDefault();
          onActivate();
        }
      }}
      className={`interactive-row ${selected ? "is-selected" : ""} ${className}`.trim()}
    >
      {children}
    </button>
  );
}

export function MetadataLine({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`metadata-line mono ${className}`.trim()}>{children}</div>;
}

export function StatusBadge({ status, compact = false }: { status: string; compact?: boolean }) {
  return (
    <span className={`status-badge status-badge--${status} mono ${compact ? "status-badge--compact" : ""}`.trim()} data-status={status}>
      <span className="status-shape" aria-hidden="true" />
      {STATUS_LABEL[status] ?? status.toUpperCase()}
    </span>
  );
}

export function isProcessGated(process: ProcessEvidence["process"]): boolean {
  const processWithEnabled = process as ProcessEvidence["process"] & { enabled?: boolean };
  const runtime = process.runtime as Record<string, unknown> | undefined;
  return processWithEnabled.enabled === false || Boolean(runtime?.disabled || runtime?.gate || runtime?.gated);
}

export function gateText(process: ProcessEvidence["process"]): string {
  const processWithEnabled = process as ProcessEvidence["process"] & { enabled?: boolean };
  const runtime = process.runtime as Record<string, unknown> | undefined;
  const gate = runtime?.gate ?? runtime?.gated;
  if (processWithEnabled.enabled === false || runtime?.disabled) return `disabled${gate ? ` · ${String(gate)}` : ""}`;
  return gate ? `gated · ${String(gate)}` : "";
}

export function CoverageStrip({
  manifest,
  rows,
  selectedWorkflowRunId,
  selectedProcessId,
  onSelectProcess,
}: {
  manifest: WorkflowManifest;
  rows: WorkflowRunRowModel[];
  selectedWorkflowRunId: string | null;
  selectedProcessId: string | null;
  onSelectProcess: (processId: string) => void;
}) {
  const selectedRow = rows.find((row) => row.workflow_run_id === selectedWorkflowRunId) ?? null;
  return (
    <div className="coverage-strip coverage-strip--stages" aria-label="compact process-stage strip">
      {manifest.processes.map((process) => {
        const evidence = selectedRow?.processes.find((p) => p.process_id === process.process_id) ?? null;
        const gated = isProcessGated(process);
        const missing = evidence?.missing ?? false;
        const notReached = !evidence;
        const failed = evidence ? runStatusForEvidence(evidence) === "error" : false;
        const status = notReached ? "not reached" : missing ? "missing" : runStatusForEvidence(evidence!);
        const label = `${process.name} stage ${gated ? "gated " : ""}${failed ? "failed" : status}`;
        return (
          <button
            type="button"
            key={process.process_id}
            data-testid="coverage-stage"
            aria-label={`stage process ${process.process_id}`}
            title={label}
            aria-pressed={selectedProcessId === process.process_id}
            onClick={() => onSelectProcess(process.process_id)}
            className={`coverage-stage ${selectedProcessId === process.process_id ? "is-selected" : ""} ${failed ? "coverage-stage--error" : ""} ${gated ? "coverage-stage--gated" : ""} ${missing ? "coverage-stage--missing" : ""} ${notReached ? "coverage-stage--not-reached" : ""}`.trim()}
          >
            <span className="coverage-stage-kind mono">{process.type}</span>
            <strong>{process.name}</strong>
            <span className="coverage-stage-state mono">
              <span className="coverage-stage-marker" aria-hidden="true">{failed ? "✕" : missing || notReached ? "◇" : "●"}</span>
              {gated ? gateText(process) : status}
            </span>
          </button>
        );
      })}
      {rows.length === 0 && manifest.processes.length === 0 && <div className="coverage-stage coverage-stage--not-reached">no process stages emitted</div>}
    </div>
  );
}

export function ProcessEvidenceRow({
  evidence,
  selected,
  onSelect,
  parentWorkflowRunId,
  orphan = false,
}: {
  evidence: ProcessEvidence;
  selected: boolean;
  onSelect: () => void;
  parentWorkflowRunId: string | null;
  orphan?: boolean;
}) {
  const status = runStatusForEvidence(evidence);
  const gated = isProcessGated(evidence.process);
  const labelPrefix = orphan ? `${evidence.process_name} unlinked evidence` : `${evidence.process_name} evidence`;
  return (
    <InteractiveRow
      className={`process-evidence-row ${gated ? "status-gated" : ""}`}
      selected={selected}
      dataGated={gated}
      onActivate={onSelect}
      ariaLabel={`${labelPrefix} ${evidence.run_id ?? "missing"}`}
    >
      <div className="row-main">
        <span className="row-title">{evidence.process_name}</span>
        <StatusBadge status={status} compact />
        {gated && <span className="gated-chip mono">{gateText(evidence.process)}</span>}
      </div>
      <MetadataLine>
        {parentWorkflowRunId ? `${parentWorkflowRunId} · ` : ""}{evidence.link} · {evidence.run_id ?? "missing run"} · {formatTime(evidence.run?.started_at)}
        {evidence.run?.evidence.legacy && " · legacy"}
      </MetadataLine>
    </InteractiveRow>
  );
}

export function WorkflowRunRow({
  row,
  expanded,
  selected,
  onSelectRow,
  onSelectEvidence,
  selection,
}: {
  row: WorkflowRunRowModel;
  expanded: boolean;
  selected: boolean;
  onSelectRow: () => void;
  onSelectEvidence: (evidence: ProcessEvidence) => void;
  selection: SelectionTuple;
}) {
  const firstError = row.processes.find((p) => runStatusForEvidence(p) === "error");
  const exactCount = row.processes.filter((p) => p.run_id && (p.link === "anchor" || p.link === "linked")).length;
  const provisionalCount = row.processes.filter((p) => p.run_id && p.link === "assumed").length;
  const missingCount = row.processes.filter((p) => p.missing).length;
  return (
    <section className={`workflow-run-section ${selected ? "is-selected" : ""}`}>
      <InteractiveRow
        className="workflow-run-row"
        selected={selected}
        expanded={expanded}
        onActivate={onSelectRow}
        ariaLabel={`WorkflowRun ${row.workflow_run_id}`}
      >
        <div className="row-main">
          <span className="row-title">{row.workflow_run_id}</span>
          <span className="run-row-actions">
            <StatusBadge status={row.status} />
            <span className="run-disclosure mono" aria-hidden="true">{expanded ? "▾" : "▸"}</span>
          </span>
        </div>
        <MetadataLine>
          {formatTime(row.started_at)} · anchor {row.workflowRun.anchor_process_id}/{row.workflowRun.anchor_run_id} · {exactCount} exact, {provisionalCount} provisional, {missingCount} missing
        </MetadataLine>
        {firstError?.run?.error?.message && <MetadataLine>failure isolated to {firstError.process_name}</MetadataLine>}
      </InteractiveRow>
      {expanded && (
        <div className="nested-evidence" role="group" aria-label={`${row.workflow_run_id} linked process evidence`}>
          {row.processes.map((evidence) => (
            <ProcessEvidenceRow
              key={`${row.workflow_run_id}:${evidence.process_id}:${evidence.run_id ?? "missing"}`}
              evidence={evidence}
              parentWorkflowRunId={row.workflow_run_id}
              selected={selection.workflow_run_id === row.workflow_run_id && selection.process_id === evidence.process_id && selection.run_id === evidence.run_id}
              onSelect={() => onSelectEvidence(evidence)}
            />
          ))}
        </div>
      )}
    </section>
  );
}

function keyValue(label: string, value: ReactNode, className = "") {
  return (
    <>
      <dt>{label}</dt>
      <dd className={className}>{value}</dd>
    </>
  );
}

export function EvidenceInspector({
  manifest,
  selection,
  note,
  linkedWorkflowRunIds = [],
}: {
  manifest: WorkflowManifest;
  selection: SelectionTuple;
  note?: string | null;
  linkedWorkflowRunIds?: string[];
}) {
  const process = selection.process_id ? manifest.processes.find((p) => p.process_id === selection.process_id) ?? null : null;
  const run = process && selection.run_id ? process.runs.find((r) => r.run_id === selection.run_id) ?? null : null;
  const workflowRun = selection.workflow_run_id ? manifest.workflow_runs?.find((wr) => wr.workflow_run_id === selection.workflow_run_id) ?? null : null;
  const exactLink = workflowRun?.links.find((l) => l.process_id === selection.process_id && l.run_id === selection.run_id)?.link;
  const link = !selection.run_id ? "none" : exactLink ?? (selection.workflow_run_id ? "temporal" : "unlinked");
  const failingStepIndex = run?.trace?.failing_step_index ?? run?.error?.failing_step_index ?? null;
  const failingStep = failingStepIndex != null ? run?.trace?.steps?.find((s) => s.index === failingStepIndex) : null;
  const runtime = (process?.runtime ?? {}) as Record<string, unknown>;
  const ioInputs = run?.io?.inputs ?? [];
  const ioOutputs = run?.io?.outputs ?? [];
  const [copyStatus, setCopyStatus] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"overview" | "steps" | "io" | "versions" | "findings">("overview");
  const relevantFindings = manifest.health_findings.filter((finding) => !finding.process_id || finding.process_id === selection.process_id);
  const copyPath = async (path: string) => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error("clipboard unavailable");
      await navigator.clipboard.writeText(path);
      setCopyStatus(`copied ${path}`);
    } catch {
      setCopyStatus("could not copy evidence path");
    }
  };

  if (!process) {
    return (
      <aside className="evidence-inspector empty-state">
        <h2>Evidence inspector</h2>
        <p className="metadata-line mono">Select a WorkflowRun or evidence row.</p>
      </aside>
    );
  }

  return (
    <aside className="evidence-inspector">
      <h2>Evidence inspector</h2>
      {run?.status === "error" && <span className="status-error compact-error-icon" aria-label="compact error marker">✕</span>}
      <MetadataLine className="selection-line">
        selection: {selection.workflow_run_id ?? "no workflow run"} / {selection.process_id ?? "no process"} / {selection.run_id ?? "no run"}
      </MetadataLine>
      {note && <div className="inspector-note mono">{note}</div>}
      {selection.run_id && !workflowRun?.links.some((l) => l.process_id === selection.process_id && l.run_id === selection.run_id) && (
        <div className="inspector-note mono">
          {linkedWorkflowRunIds.length > 0 ? `linked into ${linkedWorkflowRunIds.length} WorkflowRun${linkedWorkflowRunIds.length === 1 ? "" : "s"}` : "not linked to a WorkflowRun"}
        </div>
      )}
      <div className="inspector-tabs" role="tablist" aria-label="Evidence inspector sections">
        {([
          ["overview", "Overview"],
          ["steps", "Steps"],
          ["io", "I/O"],
          ["versions", "Versions"],
          ["findings", "Findings"],
        ] as const).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            id={`inspector-tab-${id}`}
            aria-controls={`inspector-panel-${id}`}
            aria-selected={activeTab === id}
            className={activeTab === id ? "is-selected" : ""}
            onClick={() => setActiveTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {activeTab === "overview" && (
        <div role="tabpanel" aria-label="Overview" id="inspector-panel-overview" aria-labelledby="inspector-tab-overview">
          <dl className="inspector-grid mono">
            {keyValue("process", `${process.name} (${process.process_id})`)}
            {keyValue("historical status", run?.status ?? process.status)}
            {keyValue("provenance", link)}
            {keyValue("confidence", link === "anchor" || link === "linked" ? "exact link" : link === "temporal" ? "timestamp containment only" : link === "none" ? "no run evidence selected" : "unlinked evidence")}
            {keyValue("evidence source", run?.evidence.source ?? "missing")}
            {keyValue("evidence path", run?.evidence.path ? <><code>{run.evidence.path}</code> <button type="button" className="copy-path" aria-label="copy evidence path" onClick={() => void copyPath(run.evidence.path!)}>copy path</button></> : "missing")}
            {run?.evidence.legacy && keyValue("legacy", "legacy evidence retained")}
            {keyValue("error", run?.error?.message ?? "—", run?.error?.message ? "status-error" : "")}
            {keyValue("failing step", failingStep ? <span className="status-error">{failingStep.index + 1}: {failingStep.name}</span> : failingStepIndex != null ? <span className="status-error">step {failingStepIndex + 1}</span> : "—")}
          </dl>
          {copyStatus && <div role="status" className="inspector-note mono">{copyStatus}</div>}
        </div>
      )}

      {activeTab === "steps" && (
        <div role="tabpanel" aria-label="Steps" id="inspector-panel-steps" aria-labelledby="inspector-tab-steps" className="inspector-tab-panel mono">
          {!run?.trace?.steps?.length && <p className="empty-state">No trace steps observed.</p>}
          {run?.trace?.steps?.map((step) => (
            <div key={`${step.index}:${step.name}`} className={`trace-step ${step.index === failingStepIndex ? "is-failing" : ""}`}>
              <span>{step.index + 1}</span>
              <strong>{step.name}</strong>
              <span>{step.kind ?? "step"}</span>
              <span>{step.status}</span>
              {step.detail && <p>{step.detail}</p>}
            </div>
          ))}
        </div>
      )}

      {activeTab === "io" && (
        <div role="tabpanel" aria-label="I/O" id="inspector-panel-io" aria-labelledby="inspector-tab-io" className="io-grid mono">
          <div>
            <h3>Inputs</h3>
            {ioInputs.length === 0 && <p>none observed</p>}
            {ioInputs.map((item) => <p key={item.path}>{item.path} {item.redacted ? "· redacted" : ""} {item.exists === false ? "· missing" : ""}</p>)}
          </div>
          <div>
            <h3>Outputs</h3>
            {ioOutputs.length === 0 && <p>none observed</p>}
            {ioOutputs.map((item) => <p key={item.path}>{item.path} {item.redacted ? "· redacted" : ""} {item.exists === false ? "· missing" : ""}</p>)}
          </div>
        </div>
      )}

      {activeTab === "versions" && (
        <div role="tabpanel" aria-label="Versions" id="inspector-panel-versions" aria-labelledby="inspector-tab-versions">
          <dl className="inspector-grid mono">
            {keyValue("model", String(run?.trace?.model ?? runtime.model ?? "unknown"))}
            {keyValue("runtime", String(runtime.runtime ?? runtime.kind ?? process.type))}
            {keyValue("version", String(runtime.version ?? process.current_version ?? "unknown"))}
          </dl>
        </div>
      )}

      {activeTab === "findings" && (
        <div role="tabpanel" aria-label="Findings" id="inspector-panel-findings" aria-labelledby="inspector-tab-findings">
          {relevantFindings.length === 0 ? <p className="empty-state mono">No relevant findings.</p> : (
            <section className="findings-list" aria-label="Relevant findings">
              <h3>Relevant findings</h3>
              {relevantFindings.map((finding) => (
                <div key={finding.finding_id} className={`finding finding--${finding.severity} mono`}>
                  <strong>{finding.severity}</strong> · {finding.type} · {finding.message}
                  {finding.path && <span> · {finding.path}</span>}
                </div>
              ))}
            </section>
          )}
        </div>
      )}
    </aside>
  );
}
