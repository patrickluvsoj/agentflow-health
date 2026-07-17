import { useEffect, useMemo, useState } from "react";
import type { WorkflowManifest } from "../types/manifest";
import {
  buildWorkflowRunRows,
  defaultEvidenceForRow,
  defaultSelection,
  deriveUnlinkedEvidence,
  formatTime,
  idUniverseKey,
  reconcileSelection,
  selectOrphanEvidence,
  type ProcessEvidence,
  type SelectionTuple,
} from "../workflowRuns";
import { PipelineGraph } from "./PipelineGraph";
import {
  CoverageStrip,
  EvidenceInspector,
  MetadataLine,
  ProcessEvidenceRow,
  StatusBadge,
  WorkflowRunRow,
} from "./WorkflowRunPrimitives";

function selectionKey(selection: SelectionTuple): string {
  return `${selection.workflow_run_id ?? ""}\u0000${selection.process_id ?? ""}\u0000${selection.run_id ?? ""}`;
}

const ORPHAN_PAGE_SIZE = 200;

type FindingWithDefinitionHints = WorkflowManifest["health_findings"][number] & {
  code?: string;
  pointer?: string;
  next_action?: string;
  nextAction?: string;
};

function definitionFinding(manifest: WorkflowManifest): FindingWithDefinitionHints | null {
  return (manifest.health_findings as FindingWithDefinitionHints[]).find((finding) => finding.severity === "critical"
    && (finding.code || finding.type === "parse_error" || finding.type === "missing_definition" || finding.type === "non_conforming_process")) ?? null;
}

function WorkflowBanners({ manifest }: { manifest: WorkflowManifest }) {
  const invalid = definitionFinding(manifest);
  const partial = manifest.scanner_metadata.partial;
  if (!invalid && !partial) return null;
  return (
    <div className="workflow-banners">
      {partial && (
        <div role="alert" aria-label="partial scan" className="inspector-note mono">
          PARTIAL SCAN · results may be incomplete. Rescan after resolving scanner warnings.
        </div>
      )}
      {invalid && (
        <div role="alert" aria-label="invalid definition" className="definition-warning mono">
          <strong>{invalid.code ?? "INVALID_DEFINITION"}</strong> · {invalid.message}
          {invalid.path && <span> · path {invalid.path}</span>}
          {invalid.pointer && <span> · pointer {invalid.pointer}</span>}
          <span> · next action {invalid.next_action ?? invalid.nextAction ?? "Fix the definition and rescan."}</span>
        </div>
      )}
    </div>
  );
}

export function WorkflowDetail({ manifest }: { manifest: WorkflowManifest }) {
  const rows = useMemo(() => buildWorkflowRunRows(manifest), [manifest]);
  const orphans = useMemo(() => deriveUnlinkedEvidence(manifest), [manifest]);
  const stableIdKey = useMemo(() => idUniverseKey(manifest), [manifest]);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(rows[0] ? [rows[0].workflow_run_id] : []));
  const [selection, setSelection] = useState<SelectionTuple>(() => defaultSelection(manifest));
  const [reconcileNote, setReconcileNote] = useState<string | null>(null);
  const [orphanNote, setOrphanNote] = useState<string | null>(null);
  const [orphanLinks, setOrphanLinks] = useState<string[]>([]);
  const [orphanLimit, setOrphanLimit] = useState(ORPHAN_PAGE_SIZE);

  useEffect(() => {
    setExpanded(new Set(rows[0] ? [rows[0].workflow_run_id] : []));
    const reconciled = reconcileSelection(manifest, selection);
    setSelection(reconciled.selection);
    setReconcileNote(reconciled.reason === "exact" ? null : reconciled.reason);
    setOrphanNote(null);
    setOrphanLinks([]);
    setOrphanLimit(ORPHAN_PAGE_SIZE);
    // reset only when the workflow changes; rescan for the same workflow reconciles IDs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [manifest.workflow_id]);

  useEffect(() => {
    const reconciled = reconcileSelection(manifest, selection);
    if (selectionKey(reconciled.selection) !== selectionKey(selection)) setSelection(reconciled.selection);
    setReconcileNote(reconciled.reason === "exact" ? null : reconciled.reason);
    if (reconciled.selection.workflow_run_id) {
      setExpanded((old) => new Set([...old, reconciled.selection.workflow_run_id!].filter((id) => rows.some((row) => row.workflow_run_id === id))));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stableIdKey]);

  const selectedWorkflowRunId = selection.workflow_run_id ?? rows[0]?.workflow_run_id ?? null;
  const selectedProcess = selection.process_id;
  const selectedRun = rows.find((r) => r.workflow_run_id === selectedWorkflowRunId)?.workflowRun ?? null;

  const selectRow = (row: ReturnType<typeof buildWorkflowRunRows>[number]) => {
    setExpanded((old) => new Set([...old, row.workflow_run_id]));
    const evidence = defaultEvidenceForRow(row);
    setSelection({ workflow_run_id: row.workflow_run_id, process_id: evidence?.process_id ?? row.workflowRun.anchor_process_id, run_id: evidence?.run_id ?? row.workflowRun.anchor_run_id ?? null });
    setOrphanNote(null);
    setOrphanLinks([]);
  };

  const toggleRow = (row: ReturnType<typeof buildWorkflowRunRows>[number]) => {
    setExpanded((old) => {
      const next = new Set(old);
      if (next.has(row.workflow_run_id)) next.delete(row.workflow_run_id);
      else next.add(row.workflow_run_id);
      return next;
    });
  };

  const selectEvidence = (workflowRunId: string, evidence: ProcessEvidence) => {
    setExpanded((old) => new Set([...old, workflowRunId]));
    setSelection({ workflow_run_id: workflowRunId, process_id: evidence.process_id, run_id: evidence.run_id });
    setOrphanNote(null);
    setOrphanLinks([]);
  };

  const selectOrphan = (evidence: ProcessEvidence) => {
    if (!evidence.run_id) return;
    const selected = selectOrphanEvidence(manifest, { process_id: evidence.process_id, run_id: evidence.run_id });
    if (selected.selection.workflow_run_id) setExpanded((old) => new Set([...old, selected.selection.workflow_run_id!]));
    setSelection(selected.selection);
    setOrphanNote(selected.note);
    setOrphanLinks(selected.linkedWorkflowRunIds);
  };

  const selectGraphProcess = (processId: string) => {
    const row = rows.find((candidate) => candidate.workflow_run_id === selectedWorkflowRunId);
    const evidence = row?.processes.find((candidate) => candidate.process_id === processId && candidate.run_id) ?? null;
    if (row && evidence) {
      selectEvidence(row.workflow_run_id, evidence);
      return;
    }
    setSelection({ workflow_run_id: selectedWorkflowRunId, process_id: processId, run_id: null });
    setOrphanNote("Stage selected; no process-run evidence is selected for this WorkflowRun.");
    setOrphanLinks([]);
  };

  const totalLinked = rows.reduce((n, row) => n + row.processes.filter((p) => p.run_id).length, 0);
  const totalMissing = rows.reduce((n, row) => n + row.processes.filter((p) => p.missing).length, 0);
  const visibleOrphans = orphans.slice(0, orphanLimit);

  return (
    <div className="workflow-detail">
      <header className="workflow-header">
        <div className="workflow-title-row">
          <h1>{manifest.name}</h1>
          <StatusBadge status={manifest.status} />
          {manifest.definition_status === "proposed" && <span className="gated-chip mono">proposed definition</span>}
        </div>
        <MetadataLine>
          source {manifest.source_system} · {manifest.processes.length} processes · {rows.length} WorkflowRuns · {totalLinked} exact links · {totalMissing} missing
        </MetadataLine>
        {manifest.summary && <p>{manifest.summary}</p>}
        <WorkflowBanners manifest={manifest} />
        {reconcileNote && <div className="inspector-note mono">{reconcileNote}</div>}
      </header>

      <CoverageStrip manifest={manifest} rows={rows} selectedWorkflowRunId={selectedWorkflowRunId} />

      <div className="workflow-layout">
        <section className="timeline-panel" aria-label="WorkflowRun timeline panel">
          <div className="section-heading">
            <h2>WorkflowRun timeline</h2>
            <MetadataLine>primary debugger view · exact tuple selection</MetadataLine>
          </div>
          {rows.length === 0 ? (
            <div className="empty-state mono">No WorkflowRun rows emitted. Showing process evidence only.</div>
          ) : rows.map((row) => (
            <WorkflowRunRow
              key={row.workflow_run_id}
              row={row}
              expanded={expanded.has(row.workflow_run_id)}
              selected={selection.workflow_run_id === row.workflow_run_id}
              selection={selection}
              onSelectRow={() => selectRow(row)}
              onToggleExpanded={() => toggleRow(row)}
              onSelectEvidence={(evidence) => selectEvidence(row.workflow_run_id, evidence)}
            />
          ))}

          <section className="orphans-panel" aria-label="Unlinked evidence">
            <div className="section-heading compact">
              <h2>Unlinked evidence</h2>
              <MetadataLine>{orphans.length} process runs absent from WorkflowRun links</MetadataLine>
            </div>
            {orphans.length === 0 && <div className="empty-state mono">No orphan process evidence.</div>}
            {visibleOrphans.map((evidence) => (
              <ProcessEvidenceRow
                key={`${evidence.process_id}:${evidence.run_id}`}
                evidence={evidence}
                parentWorkflowRunId={null}
                orphan
                selected={selection.process_id === evidence.process_id && selection.run_id === evidence.run_id && !rows.some((row) => row.workflow_run_id === selection.workflow_run_id && row.processes.some((p) => p.process_id === evidence.process_id && p.run_id === evidence.run_id))}
                onSelect={() => selectOrphan(evidence)}
              />
            ))}
            {orphanLimit < orphans.length && (
              <button
                type="button"
                className="show-more-evidence mono"
                onClick={() => setOrphanLimit((value) => Math.min(value + ORPHAN_PAGE_SIZE, orphans.length))}
              >
                show {Math.min(ORPHAN_PAGE_SIZE, orphans.length - orphanLimit)} more unlinked runs
              </button>
            )}
          </section>
        </section>

        <EvidenceInspector manifest={manifest} selection={selection} note={orphanNote} linkedWorkflowRunIds={orphanLinks} />
      </div>

      <section className="graph-panel" aria-label="Stage graph orientation">
        <div className="section-heading compact">
          <h2>Stage strip / graph orientation</h2>
          <MetadataLine>orientation only; timeline selection remains primary · selected run {selectedWorkflowRunId ?? "none"} · {formatTime(selectedRun?.started_at)}</MetadataLine>
        </div>
        <PipelineGraph manifest={manifest} run={selectedRun} selectedProcess={selectedProcess} onSelectProcess={selectGraphProcess} />
      </section>
    </div>
  );
}
