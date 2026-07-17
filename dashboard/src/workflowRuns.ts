import type { IndexWorkflow } from "./api";
import type { WorkflowManifest } from "./types/manifest";

export type WorkflowRun = NonNullable<WorkflowManifest["workflow_runs"]>[number];
export type Process = WorkflowManifest["processes"][number];
export type ProcessRun = Process["runs"][number];
export type Link = WorkflowRun["links"][number];

export interface SelectionTuple {
  workflow_run_id: string | null;
  process_id: string | null;
  run_id: string | null;
}

export interface Bucket {
  id: "error" | "warning" | "unknown" | "ok" | "proposed";
  title: string;
  items: IndexWorkflow[];
}

export interface ProcessEvidence {
  process_id: string;
  process_name: string;
  process: Process;
  run_id: string | null;
  run: ProcessRun | null;
  link: Link["link"] | "unlinked";
  workflow_run_id: string | null;
  missing: boolean;
}

export interface WorkflowRunRowModel {
  workflow_run_id: string;
  workflowRun: WorkflowRun;
  started_at: string | null;
  status: WorkflowRun["status"];
  processes: ProcessEvidence[];
}

export interface OrphanSelection {
  selection: SelectionTuple;
  linkedWorkflowRunIds: string[];
  note: string;
}

const BUCKETS: Omit<Bucket, "items">[] = [
  { id: "error", title: "ERRORS" },
  { id: "warning", title: "WARNINGS" },
  { id: "unknown", title: "UNKNOWN / NEVER RUN" },
  { id: "ok", title: "HEALTHY" },
  { id: "proposed", title: "PROPOSED" },
];

function epoch(value: string | null | undefined): number | null {
  if (!value) return null;
  const t = Date.parse(value);
  return Number.isFinite(t) ? t : null;
}

function newestFirst(a: { last_run_at?: string | null; started_at?: string | null; name?: string; workflow_id?: string; workflow_run_id?: string }, b: typeof a): number {
  const at = epoch(a.last_run_at ?? a.started_at ?? null);
  const bt = epoch(b.last_run_at ?? b.started_at ?? null);
  if (at != null && bt != null && at !== bt) return bt - at;
  if (at != null && bt == null) return -1;
  if (at == null && bt != null) return 1;
  const an = a.name ?? a.workflow_id ?? a.workflow_run_id ?? "";
  const bn = b.name ?? b.workflow_id ?? b.workflow_run_id ?? "";
  const byName = an.localeCompare(bn);
  if (byName !== 0) return byName;
  return String(a.workflow_id ?? a.workflow_run_id ?? "").localeCompare(String(b.workflow_id ?? b.workflow_run_id ?? ""));
}

export function sortWorkflowBuckets(workflows: IndexWorkflow[]): Bucket[] {
  return BUCKETS.map((bucket) => ({
    ...bucket,
    items: workflows
      .filter((w) => bucket.id === "proposed" ? w.definition_status === "proposed" : w.definition_status !== "proposed" && w.status === bucket.id)
      .sort(newestFirst),
  }));
}

export function workflowRuns(manifest: WorkflowManifest): WorkflowRun[] {
  return [...(manifest.workflow_runs ?? [])].sort((a, b) => newestFirst({ ...a, started_at: a.started_at ?? null }, { ...b, started_at: b.started_at ?? null }));
}

export function findProcess(manifest: WorkflowManifest, processId: string | null): Process | null {
  return processId ? manifest.processes.find((p) => p.process_id === processId) ?? null : null;
}

export function findRun(process: Process | null, runId: string | null): ProcessRun | null {
  return process && runId ? process.runs.find((r) => r.run_id === runId) ?? null : null;
}

export function linkedRunIds(manifest: WorkflowManifest): Set<string> {
  const ids = new Set<string>();
  for (const wr of manifest.workflow_runs ?? []) {
    for (const link of wr.links) {
      if (link.run_id) ids.add(`${link.process_id}\u0000${link.run_id}`);
    }
  }
  return ids;
}

export function deriveUnlinkedEvidence(manifest: WorkflowManifest): ProcessEvidence[] {
  const linked = linkedRunIds(manifest);
  return manifest.processes.flatMap((process) => process.runs
    .filter((run) => !linked.has(`${process.process_id}\u0000${run.run_id}`))
    .map((run) => ({
      process_id: process.process_id,
      process_name: process.name,
      process,
      run_id: run.run_id,
      run,
      link: "unlinked" as const,
      workflow_run_id: null,
      missing: false,
    })))
    .sort((a, b) => newestFirst({ started_at: a.run?.started_at ?? null, name: a.process_name, workflow_id: a.run_id ?? undefined }, { started_at: b.run?.started_at ?? null, name: b.process_name, workflow_id: b.run_id ?? undefined }));
}

export function buildWorkflowRunRows(manifest: WorkflowManifest): WorkflowRunRowModel[] {
  return workflowRuns(manifest).map((wr) => ({
    workflow_run_id: wr.workflow_run_id,
    workflowRun: wr,
    started_at: wr.started_at ?? null,
    status: wr.status,
    processes: wr.links.map((link) => {
      const process = findProcess(manifest, link.process_id);
      const run = findRun(process, link.run_id ?? null);
      return {
        process_id: link.process_id,
        process_name: process?.name ?? link.process_id,
        process: process!,
        run_id: link.run_id ?? null,
        run,
        link: link.link,
        workflow_run_id: wr.workflow_run_id,
        missing: link.link === "missing" || !link.run_id || !run,
      };
    }).filter((p) => p.process),
  }));
}

function containsRun(wr: WorkflowRun, run: ProcessRun): boolean {
  const start = epoch(wr.started_at ?? null);
  const end = epoch(wr.ended_at ?? null);
  const runStart = epoch(run.started_at ?? null);
  if (start == null || runStart == null) return false;
  return runStart >= start && (end == null || runStart <= end);
}

export function containingWorkflowRuns(manifest: WorkflowManifest, processId: string, runId: string): WorkflowRun[] {
  const process = findProcess(manifest, processId);
  const run = findRun(process, runId);
  if (!run) return [];
  return workflowRuns(manifest).filter((wr) => containsRun(wr, run));
}

export function selectOrphanEvidence(manifest: WorkflowManifest, target: { process_id: string; run_id: string }): OrphanSelection {
  const containing = containingWorkflowRuns(manifest, target.process_id, target.run_id);
  const ids = containing.map((wr) => wr.workflow_run_id);
  const selectedWorkflowRun = ids[0] ?? null;
  return {
    selection: { workflow_run_id: selectedWorkflowRun, process_id: target.process_id, run_id: target.run_id },
    linkedWorkflowRunIds: ids,
    note: ids.length > 0
      ? `Unlinked evidence; timestamp falls inside ${ids.length} WorkflowRun${ids.length === 1 ? "" : "s"}.`
      : "Unlinked evidence; not inside any WorkflowRun.",
  };
}

export function selectionExists(manifest: WorkflowManifest, selection: SelectionTuple): boolean {
  if (!selection.process_id || !selection.run_id) return false;
  const process = findProcess(manifest, selection.process_id);
  if (!findRun(process, selection.run_id)) return false;
  if (!selection.workflow_run_id) return true;
  return (manifest.workflow_runs ?? []).some((wr) => wr.workflow_run_id === selection.workflow_run_id
    && wr.links.some((link) => link.process_id === selection.process_id && link.run_id === selection.run_id));
}

export function defaultEvidenceForRow(row: WorkflowRunRowModel): ProcessEvidence | null {
  const failingLinked = row.processes.find((p) => p.run_id && runStatusForEvidence(p) === "error");
  if (failingLinked) return failingLinked;
  const anchorExact = row.processes.find((p) => p.process_id === row.workflowRun.anchor_process_id && p.run_id === row.workflowRun.anchor_run_id);
  if (anchorExact) return anchorExact;
  const anchorLink = row.processes.find((p) => p.link === "anchor" && p.run_id);
  if (anchorLink) return anchorLink;
  return row.processes.find((p) => p.run_id) ?? row.processes[0] ?? null;
}

export function idUniverseKey(manifest: WorkflowManifest): string {
  const workflowRunIds = workflowRuns(manifest).map((wr) => [
    wr.workflow_run_id,
    ...wr.links.map((link) => `${link.process_id}:${link.run_id ?? "missing"}:${link.link}`),
  ].join("|"));
  const processRunIds = manifest.processes.map((process) => [
    process.process_id,
    ...process.runs.map((run) => run.run_id).sort(),
  ].join("|"));
  return [...workflowRunIds, ...processRunIds].join("\u0001");
}

export function defaultSelection(manifest: WorkflowManifest): SelectionTuple {
  const rows = buildWorkflowRunRows(manifest);
  const orphans = deriveUnlinkedEvidence(manifest);
  if (manifest.status === "error") {
    const failed = [
      ...rows.flatMap((row) => row.processes),
      ...orphans,
    ]
      .filter((evidence) => evidence.run_id && runStatusForEvidence(evidence) === "error")
      .sort((a, b) => newestFirst(
        { started_at: a.run?.started_at ?? null, name: a.process_name, workflow_run_id: a.workflow_run_id ?? undefined },
        { started_at: b.run?.started_at ?? null, name: b.process_name, workflow_run_id: b.workflow_run_id ?? undefined },
      ));
    const newestFailure = failed[0];
    if (newestFailure) {
      return {
        workflow_run_id: newestFailure.workflow_run_id,
        process_id: newestFailure.process_id,
        run_id: newestFailure.run_id,
      };
    }
  }
  const row = rows[0];
  const preferred = row ? defaultEvidenceForRow(row) : null;
  if (row && preferred) {
    return { workflow_run_id: row.workflow_run_id, process_id: preferred.process_id, run_id: preferred.run_id };
  }
  const orphan = orphans[0];
  if (orphan?.run_id) return { workflow_run_id: null, process_id: orphan.process_id, run_id: orphan.run_id };
  const process = manifest.processes[0];
  return { workflow_run_id: null, process_id: process?.process_id ?? null, run_id: null };
}

export function reconcileSelection(manifest: WorkflowManifest, previous: SelectionTuple | null): { selection: SelectionTuple; reason: string } {
  if (previous && selectionExists(manifest, previous)) return { selection: previous, reason: "exact" };

  if ((manifest.workflow_runs ?? []).length === 0) {
    const fallback = defaultSelection(manifest);
    return {
      selection: fallback,
      reason: fallback.workflow_run_id
        ? "previous selection disappeared; selected newest WorkflowRun deterministically."
        : "previous selection disappeared; selected newest unlinked evidence deterministically.",
    };
  }

  if (previous?.process_id && previous.run_id) {
    const matchingRow = workflowRuns(manifest).find((wr) => wr.links.some((link) => link.process_id === previous.process_id && link.run_id === previous.run_id));
    if (matchingRow) {
      return {
        selection: { workflow_run_id: matchingRow.workflow_run_id, process_id: previous.process_id, run_id: previous.run_id },
        reason: "workflow-run-id changed; kept the same process/run evidence in the newest matching WorkflowRun.",
      };
    }
    if (findRun(findProcess(manifest, previous.process_id), previous.run_id)) {
      return {
        selection: { workflow_run_id: null, process_id: previous.process_id, run_id: previous.run_id },
        reason: "previous WorkflowRun link disappeared; kept the process/run as unlinked evidence.",
      };
    }
  }

  const fallback = defaultSelection(manifest);
  return {
    selection: fallback,
    reason: fallback.workflow_run_id
      ? "previous selection disappeared; selected newest WorkflowRun deterministically."
      : "previous selection disappeared; selected newest unlinked evidence deterministically.",
  };
}

export function runStatusForEvidence(evidence: ProcessEvidence): string {
  return evidence.run?.status ?? (evidence.missing ? "missing" : evidence.process.status);
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "unknown";
  const t = epoch(value);
  if (t == null) return "invalid";
  return value.slice(0, 16).replace("T", " ");
}
