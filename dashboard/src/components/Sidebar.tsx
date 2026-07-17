// Workflow list — release 1 taxonomy: five stable buckets, each sorted by emitted
// last_run_at newest-first. Empty non-error buckets keep their taxonomy/count.
import type { IndexWorkflow, ScanIndex } from "../api";
import { useState } from "react";
import { formatTime, sortWorkflowBuckets } from "../workflowRuns";
import { InteractiveRow, MetadataLine, StatusBadge } from "./WorkflowRunPrimitives";

function Row({ w, selected, onSelect }: { w: IndexWorkflow; selected: boolean; onSelect: (id: string) => void }) {
  return (
    <InteractiveRow
      ariaLabel={`${w.name} workflow`}
      selected={selected}
      className="sidebar-row"
      onActivate={() => onSelect(w.workflow_id)}
    >
      <div className="row-main">
        <span className="row-title sidebar-name" title={w.name}>{w.name}</span>
        <StatusBadge status={w.status} compact />
      </div>
      <MetadataLine>
        {w.definition_status === "single" && <span>single · </span>}
        {w.failing_process && <span className="compact-error-marker">✕ {w.failing_process} · </span>}
        {w.missing_artifacts > 0 && <span>{w.missing_artifacts} missing · </span>}
        <span>{formatTime(w.last_run_at)}</span>
      </MetadataLine>
    </InteractiveRow>
  );
}

function Group({ bucket, selected, onSelect }: {
  bucket: ReturnType<typeof sortWorkflowBuckets>[number]; selected: string | null; onSelect: (id: string) => void;
}) {
  const defaultOpen = bucket.items.length > 0 && (bucket.id === "error" || bucket.id === "warning" || bucket.id === "unknown");
  const [open, setOpen] = useState(defaultOpen);
  const label = `${bucket.title} (${bucket.items.length})`;
  return (
    <section className={`sidebar-bucket sidebar-bucket--${bucket.id}`} data-testid={`bucket-${bucket.id}`}>
      <button
        type="button"
        className="bucket-heading mono"
        aria-expanded={open}
        aria-controls={`bucket-${bucket.id}-items`}
        onClick={() => setOpen((value) => !value)}
      >
        <span aria-hidden="true">{open ? "▾" : "▸"}</span>
        <span>{label}</span>
      </button>
      <div id={`bucket-${bucket.id}-items`}>
        {open && bucket.items.map((w) => (
          <Row key={w.workflow_id} w={w} selected={selected === w.workflow_id} onSelect={onSelect} />
        ))}
      </div>
    </section>
  );
}

export function Sidebar({ index, selected, onSelect }: {
  index: ScanIndex; selected: string | null; onSelect: (id: string) => void;
}) {
  const buckets = sortWorkflowBuckets(index.workflows);
  return (
    <nav className="sidebar" aria-label="Workflows" tabIndex={0}>
      <div className="sidebar-title">
        <div>Hermes Workflow Debugger</div>
        <MetadataLine>WORKFLOWS · {index.workflows.length}</MetadataLine>
      </div>
      {buckets.map((bucket) => <Group key={bucket.id} bucket={bucket} selected={selected} onSelect={onSelect} />)}
    </nav>
  );
}
