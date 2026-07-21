import React from "react";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { ScanIndex } from "./api";
import { Sidebar } from "./components/Sidebar";
import { WorkflowDetail } from "./components/WorkflowDetail";
import type { WorkflowManifest } from "./types/manifest";
import {
  buildWorkflowRunRows,
  deriveUnlinkedEvidence,
  defaultSelection,
  reconcileSelection,
  selectOrphanEvidence,
  sortWorkflowBuckets,
  type SelectionTuple,
} from "./workflowRuns";

vi.mock("@xyflow/react", () => ({
  ReactFlowProvider: ({ children }: { children: React.ReactNode }) => <div data-testid="flow-provider">{children}</div>,
  ReactFlow: ({ onNodeClick }: { onNodeClick?: (event: unknown, node: { id: string; type: string }) => void }) => (
    <div data-testid="pipeline-graph">
      <button type="button" aria-label="graph process render" onClick={() => onNodeClick?.({}, { id: "render", type: "process" })}>render graph node</button>
      <button type="button" aria-label="graph process gate" onClick={() => onNodeClick?.({}, { id: "gate", type: "process" })}>gate graph node</button>
    </div>
  ),
  Handle: () => null,
  Position: { Left: "left", Right: "right" },
  useReactFlow: () => ({ setCenter: vi.fn(), getNode: () => null }),
}));

function manifest(overrides: Partial<WorkflowManifest> = {}): WorkflowManifest {
  return {
    schema_version: "0.3",
    workflow_id: "wf-release",
    name: "Release workflow",
    summary: "Exercises workflow-run-first UI",
    source_system: "hermes_cron",
    definition_status: "confirmed",
    status: "error",
    owner: null,
    anchor_process_id: "anchor",
    primary_skill: "release-skill",
    processes: [
      {
        process_id: "anchor",
        type: "cron",
        name: "Anchor cron",
        status: "error",
        schedule: "0 * * * *",
        next_run_at: null,
        definition_refs: [{ kind: "cron_prompt", path: "/cron/anchor.md", exists: true }],
        referenced_skills: [{ name: "release-skill", exists: true, version: "1.0.0" }],
        runtime: { model: "claude-sonnet", version: "2026.7", disabled: false },
        current_version: "v2",
        runs: [
          {
            run_id: "a2",
            process_id: "anchor",
            started_at: "2026-07-16T10:05:00Z",
            ended_at: "2026-07-16T10:10:00Z",
            status: "error",
            error: { message: "boom: exact failing message", failing_step_index: 1 },
            evidence: { source: "run_record", path: "/runs/a2.json" },
            trace: {
              failing_step_index: 1,
              message_count: 7,
              model: "claude-sonnet",
              steps: [
                { index: 0, kind: "script", name: "prepare", status: "ok", detail: "ready", duration_s: 1 },
                { index: 1, kind: "tool_call", name: "submit", status: "error", detail: "boom: exact failing message", duration_s: 2 },
              ],
            },
            io: { inputs: [{ path: "/in.json", exists: true }], outputs: [{ path: "/out.json", exists: false }] },
          },
          {
            run_id: "a1",
            process_id: "anchor",
            started_at: "2026-07-15T09:00:00Z",
            ended_at: "2026-07-15T09:05:00Z",
            status: "ok",
            evidence: { source: "session", path: "/sessions/a1.json", legacy: true },
            trace: { steps: [] },
          },
        ],
      },
      {
        process_id: "render",
        type: "script",
        name: "Render report",
        status: "ok",
        schedule: null,
        next_run_at: null,
        definition_refs: [{ kind: "script", path: "/scripts/render.ts", exists: true }],
        runtime: { model: "gpt-5.5", runtime: "node", version: "20" },
        current_version: "v1",
        runs: [
          {
            run_id: "b2",
            process_id: "render",
            started_at: "2026-07-16T10:12:00Z",
            ended_at: "2026-07-16T10:16:00Z",
            status: "ok",
            evidence: { source: "state_file", path: "/runs/b2.json" },
            trace: { steps: [{ index: 0, name: "render", status: "ok", kind: "script" }] },
          },
          {
            run_id: "b-orphan-contained",
            process_id: "render",
            started_at: "2026-07-16T10:30:00Z",
            ended_at: "2026-07-16T10:31:00Z",
            status: "ok",
            evidence: { source: "cron_output", path: "/runs/orphan-contained.log", legacy: true },
          },
          {
            run_id: "b-orphan-free",
            process_id: "render",
            started_at: "2026-07-13T08:00:00Z",
            ended_at: "2026-07-13T08:02:00Z",
            status: "unknown",
            evidence: { source: "cron_state" },
          },
        ],
      },
      {
        process_id: "gate",
        type: "skill",
        name: "Manual approval gate",
        status: "ok",
        schedule: null,
        next_run_at: null,
        definition_refs: [],
        runtime: { disabled: true, gate: "manual approval", version: "1" },
        runs: [],
      },
    ],
    data_nodes: [],
    edges: [
      { from: "anchor", to: "render", provenance: "definition", confidence: "high", direction_status: "confirmed" },
      { from: "render", to: "gate", provenance: "definition", confidence: "high", direction_status: "confirmed" },
    ],
    workflow_runs: [
      {
        workflow_run_id: "wr-new",
        anchor_process_id: "anchor",
        anchor_run_id: "a2",
        status: "error",
        started_at: "2026-07-16T10:00:00Z",
        ended_at: "2026-07-16T11:00:00Z",
        links: [
          { process_id: "anchor", run_id: "a2", link: "anchor" },
          { process_id: "render", run_id: "b2", link: "linked" },
          { process_id: "gate", link: "missing" },
        ],
      },
      {
        workflow_run_id: "wr-old",
        anchor_process_id: "anchor",
        anchor_run_id: "a1",
        status: "ok",
        started_at: "2026-07-15T09:00:00Z",
        ended_at: "2026-07-15T10:00:00Z",
        links: [{ process_id: "anchor", run_id: "a1", link: "anchor" }],
      },
    ],
    health_findings: [{ finding_id: "hf1", type: "missing_artifact", severity: "critical", message: "output is missing", path: "/out.json", process_id: "anchor" }],
    what_changed: null,
    last_known_good: null,
    scanner_metadata: { scanner_version: "1", scanned_at: "2026-07-16T12:00:00Z", profile_path: "/profile", profile_theme: null },
    ...overrides,
  };
}

function index(workflows: ScanIndex["workflows"]): ScanIndex {
  return {
    generated_at: "2026-07-16T12:00:00Z",
    scanner_version: "1",
    profile_path: "/profile",
    profile_theme: null,
    partial: false,
    evidence_reused: 1,
    evidence_derived: 2,
    redactions_applied: 0,
    attribution: { total_chat_sessions: 0, attributed: 0, unattributed: 0, per_workflow: {} },
    workflows,
  };
}

describe("workflow run helpers", () => {
  it("sorts sidebar buckets newest-first with deterministic ties and invalid/null last", () => {
    const buckets = sortWorkflowBuckets([
      { workflow_id: "e-null", name: "Null last", status: "error", definition_status: "confirmed", last_run_at: null, failing_process: null, missing_artifacts: 0, process_count: 1 },
      { workflow_id: "e-invalid", name: "Invalid last", status: "error", definition_status: "confirmed", last_run_at: "not-a-date", failing_process: null, missing_artifacts: 0, process_count: 1 },
      { workflow_id: "e-old", name: "Old", status: "error", definition_status: "confirmed", last_run_at: "2026-07-14T00:00:00Z", failing_process: null, missing_artifacts: 0, process_count: 1 },
      { workflow_id: "e-beta", name: "Beta tie", status: "error", definition_status: "confirmed", last_run_at: "2026-07-16T00:00:00Z", failing_process: null, missing_artifacts: 0, process_count: 1 },
      { workflow_id: "e-alpha", name: "Alpha tie", status: "error", definition_status: "confirmed", last_run_at: "2026-07-16T00:00:00Z", failing_process: null, missing_artifacts: 0, process_count: 1 },
      { workflow_id: "p", name: "Proposed", status: "ok", definition_status: "proposed", last_run_at: "2026-07-17T00:00:00Z", failing_process: null, missing_artifacts: 0, process_count: 1 },
    ]);

    expect(buckets.map((b) => [b.id, b.items.length])).toEqual([
      ["error", 5],
      ["warning", 0],
      ["unknown", 0],
      ["ok", 0],
      ["proposed", 1],
    ]);
    expect(buckets[0].items.map((w) => w.workflow_id)).toEqual(["e-alpha", "e-beta", "e-old", "e-invalid", "e-null"]);
  });

  it("builds rows from workflow_runs links and derives only unlinked process evidence", () => {
    const m = manifest();
    const rows = buildWorkflowRunRows(m);
    expect(rows.map((r) => r.workflow_run_id)).toEqual(["wr-new", "wr-old"]);
    expect(rows[0].processes.map((p) => [p.process_id, p.run_id, p.link])).toEqual([
      ["anchor", "a2", "anchor"],
      ["render", "b2", "linked"],
      ["gate", null, "missing"],
    ]);
    expect(deriveUnlinkedEvidence(m).map((e) => [e.process_id, e.run_id])).toEqual([
      ["render", "b-orphan-contained"],
      ["render", "b-orphan-free"],
    ]);
  });

  it("reconciles exact selection or reports deterministic fallback after rescan", () => {
    const previous: SelectionTuple = { workflow_run_id: "wr-new", process_id: "render", run_id: "b2" };
    expect(reconcileSelection(manifest(), previous)).toMatchObject({ selection: previous, reason: "exact" });

    const rescanned = manifest({ workflow_runs: [{ ...manifest().workflow_runs![0], workflow_run_id: "wr-rescanned" }] });
    expect(reconcileSelection(rescanned, previous)).toEqual({
      selection: { workflow_run_id: "wr-rescanned", process_id: "render", run_id: "b2" },
      reason: "workflow-run-id changed; kept the same process/run evidence in the newest matching WorkflowRun.",
    });

    const noMatch = manifest({ workflow_runs: [] });
    expect(reconcileSelection(noMatch, previous).reason).toBe("previous selection disappeared; selected newest unlinked evidence deterministically.");
  });

  it("selects orphan evidence through newest containing WorkflowRun when available and never fabricates a link", () => {
    expect(selectOrphanEvidence(manifest(), { process_id: "render", run_id: "b-orphan-contained" })).toEqual({
      selection: { workflow_run_id: "wr-new", process_id: "render", run_id: "b-orphan-contained" },
      linkedWorkflowRunIds: ["wr-new"],
      note: "Unlinked evidence; timestamp falls inside 1 WorkflowRun.",
    });
    expect(selectOrphanEvidence(manifest(), { process_id: "render", run_id: "b-orphan-free" })).toEqual({
      selection: { workflow_run_id: null, process_id: "render", run_id: "b-orphan-free" },
      linkedWorkflowRunIds: [],
      note: "Unlinked evidence; not inside any WorkflowRun.",
    });
  });

  it("defaults workflow selection to the failing linked ProcessRun before healthy evidence or anchor", () => {
    const base = manifest();
    const m = manifest({
      workflow_runs: [{
        ...base.workflow_runs![0],
        links: [
          { process_id: "render", run_id: "b2", link: "anchor" },
          { process_id: "anchor", run_id: "a2", link: "linked" },
        ],
      }],
    });

    expect(defaultSelection(m)).toEqual({ workflow_run_id: "wr-new", process_id: "anchor", run_id: "a2" });
  });

  it("defaults an error workflow to the newest failing unlinked run when linked WorkflowRuns are healthy", () => {
    const base = manifest();
    const render = base.processes.find((process) => process.process_id === "render")!;
    const failingOrphan = {
      ...render.runs.find((run) => run.run_id === "b-orphan-contained")!,
      status: "error" as const,
      error: { message: "sourcing failed", failing_step_index: null },
      started_at: "2026-07-16T12:00:00Z",
    };
    const healthyAnchor = {
      ...base.processes.find((process) => process.process_id === "anchor")!,
      status: "ok" as const,
      runs: base.processes.find((process) => process.process_id === "anchor")!.runs.map((run) => ({ ...run, status: "ok" as const, error: null })),
    };
    const m = manifest({
      status: "error",
      processes: [healthyAnchor, { ...render, status: "error", runs: [failingOrphan, ...render.runs.filter((run) => run.run_id !== failingOrphan.run_id)] }, base.processes[2]],
      workflow_runs: base.workflow_runs!.map((row) => ({ ...row, status: "ok" as const })),
    });

    expect(defaultSelection(m)).toEqual({ workflow_run_id: null, process_id: "render", run_id: "b-orphan-contained" });
  });
});

describe("Sidebar buckets", () => {
  it("renders all five taxonomy buckets with counts and selects by click or Space", async () => {
    const onSelect = vi.fn();
    render(<Sidebar selected="e-alpha" onSelect={onSelect} index={index([
      { workflow_id: "e-old", name: "Old", status: "error", definition_status: "confirmed", last_run_at: "2026-07-14T00:00:00Z", failing_process: null, missing_artifacts: 0, process_count: 1 },
      { workflow_id: "e-alpha", name: "Alpha", status: "error", definition_status: "confirmed", last_run_at: "2026-07-16T00:00:00Z", failing_process: "Anchor cron", missing_artifacts: 1, process_count: 2 },
      { workflow_id: "p", name: "Proposed", status: "ok", definition_status: "proposed", last_run_at: null, failing_process: null, missing_artifacts: 0, process_count: 1 },
    ])} />);

    expect(screen.getByText("ERRORS (2)")).toBeInTheDocument();
    expect(screen.getByText("WARNINGS (0)")).toBeInTheDocument();
    expect(screen.getByText("UNKNOWN / NEVER RUN (0)")).toBeInTheDocument();
    expect(screen.getByText("HEALTHY (0)")).toBeInTheDocument();
    expect(screen.getByText("PROPOSED (1)")).toBeInTheDocument();
    const errorGroup = screen.getByTestId("bucket-error");
    expect(within(errorGroup).getAllByRole("button", { name: /workflow/i }).map((r) => r.textContent)).toEqual([
      expect.stringContaining("Alpha"),
      expect.stringContaining("Old"),
    ]);
    const alpha = screen.getByRole("button", { name: /Alpha workflow/i });
    expect(alpha).toHaveClass("is-selected");
    expect(alpha).toHaveAttribute("aria-current", "page");
    alpha.focus();
    await userEvent.keyboard("{Space}");
    expect(onSelect).toHaveBeenCalledWith("e-alpha");

    const compactSelector = screen.getByRole("combobox", { name: "Select workflow" });
    expect(compactSelector).toHaveValue("e-alpha");
    await userEvent.selectOptions(compactSelector, "e-old");
    expect(onSelect).toHaveBeenCalledWith("e-old");
  });

  it("keeps Healthy and Proposed collapsed by default behind keyboard disclosure controls", async () => {
    const onSelect = vi.fn();
    render(<Sidebar selected={null} onSelect={onSelect} index={index([
      { workflow_id: "healthy", name: "Healthy workflow", status: "ok", definition_status: "confirmed", last_run_at: "2026-07-16T00:00:00Z", failing_process: null, missing_artifacts: 0, process_count: 1 },
      { workflow_id: "proposed", name: "Proposed workflow", status: "ok", definition_status: "proposed", last_run_at: "2026-07-17T00:00:00Z", failing_process: null, missing_artifacts: 0, process_count: 1 },
    ])} />);

    const healthy = screen.getByRole("button", { name: "HEALTHY (1)" });
    const proposed = screen.getByRole("button", { name: "PROPOSED (1)" });
    expect(healthy).toHaveAttribute("aria-expanded", "false");
    expect(proposed).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: /Healthy workflow workflow/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Proposed workflow workflow/i })).not.toBeInTheDocument();

    healthy.focus();
    await userEvent.keyboard("{Enter}");
    expect(healthy).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: /Healthy workflow workflow/i })).toBeInTheDocument();

    proposed.focus();
    await userEvent.keyboard(" ");
    expect(proposed).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: /Proposed workflow workflow/i })).toBeInTheDocument();
  });
});

describe("WorkflowDetail workflow-run-first UI", () => {
  it("clicks and keyboard-activates WorkflowRun rows with aria-expanded and exact nested selection", async () => {
    render(<WorkflowDetail manifest={manifest()} />);

    expect(screen.getByRole("heading", { name: /WorkflowRun timeline/i })).toBeInTheDocument();
    expect(screen.queryByTestId("pipeline-graph")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Collapse run/i })).not.toBeInTheDocument();
    expect(screen.getByLabelText("workflow summary metrics")).toHaveTextContent("STAGES 3");
    expect(screen.getByLabelText("workflow summary metrics")).toHaveTextContent("RUNS 2");
    const row = screen.getByRole("button", { name: /WorkflowRun wr-new/i });
    expect(row).toHaveAttribute("aria-expanded", "true");

    const old = screen.getByRole("button", { name: /WorkflowRun wr-old/i });
    await userEvent.click(old);
    expect(old).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/selection: wr-old \/ anchor \/ a1/i)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Render report evidence b2/i }));
    expect(screen.getByText(/selection: wr-new \/ render \/ b2/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Evidence inspector/i })).toBeInTheDocument();
    expect(screen.getByText("/runs/b2.json")).toBeInTheDocument();

    row.focus();
    await userEvent.keyboard("{Enter}");
    expect(row).toHaveAttribute("aria-expanded", "false");
    await userEvent.keyboard("{Enter}");
    expect(row).toHaveAttribute("aria-expanded", "true");
  });

  it("separates exact and provisional lineage counts", () => {
    const base = manifest();
    const provisional = manifest({
      workflow_runs: base.workflow_runs!.map((workflowRun, indexValue) => indexValue === 0 ? {
        ...workflowRun,
        links: workflowRun.links.map((link) => link.process_id === "render" ? { ...link, link: "assumed" as const } : link),
      } : workflowRun),
    });

    render(<WorkflowDetail manifest={provisional} />);
    expect(screen.getByText(/2 exact links · 1 provisional · 1 missing/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /WorkflowRun wr-new/i })).toHaveTextContent("1 exact, 1 provisional, 1 missing");
    expect(screen.queryByText(/3 exact links/i)).not.toBeInTheDocument();
  });

  it("selects compact strip stages through exact linked evidence or an explicit no-run stage state", async () => {
    render(<WorkflowDetail manifest={manifest()} />);

    await userEvent.click(screen.getByRole("button", { name: "stage process render" }));
    expect(screen.getByText(/selection: wr-new \/ render \/ b2/i)).toBeInTheDocument();
    expect(screen.getByText("exact link")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "stage process gate" }));
    expect(screen.getByText(/selection: wr-new \/ gate \/ no run/i)).toBeInTheDocument();
    expect(screen.getByText("Stage selected; no process-run evidence is selected for this WorkflowRun.")).toBeInTheDocument();
    expect(screen.getByText("no run evidence selected")).toBeInTheDocument();
    expect(screen.queryByText("timestamp containment only")).not.toBeInTheDocument();
  });

  it("selects orphan rows with containing WorkflowRun note or no fictitious link", async () => {
    render(<WorkflowDetail manifest={manifest()} />);

    await userEvent.click(screen.getByRole("button", { name: /Render report unlinked evidence b-orphan-contained/i }));
    expect(screen.getByText(/selection: wr-new \/ render \/ b-orphan-contained/i)).toBeInTheDocument();
    expect(screen.getByText("Unlinked evidence; timestamp falls inside 1 WorkflowRun.")).toBeInTheDocument();
    expect(screen.getByText("linked into 1 WorkflowRun")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Render report unlinked evidence b-orphan-free/i }));
    expect(screen.getByText(/selection: no workflow run \/ render \/ b-orphan-free/i)).toBeInTheDocument();
    expect(screen.getByText("not linked to a WorkflowRun")).toBeInTheDocument();
  });

  it("caps initial unlinked evidence rendering and reveals deterministic pages", async () => {
    const base = manifest();
    const renderProcess = base.processes.find((process) => process.process_id === "render")!;
    const template = renderProcess.runs[0];
    const manyOrphans = Array.from({ length: 205 }, (_, indexValue) => ({
      ...template,
      run_id: `orphan-${String(indexValue).padStart(3, "0")}`,
      started_at: `2026-07-14T${String(Math.floor(indexValue / 60) % 24).padStart(2, "0")}:${String(indexValue % 60).padStart(2, "0")}:00Z`,
    }));
    const large = manifest({
      processes: base.processes.map((process) => process.process_id === "render" ? { ...process, runs: [template, ...manyOrphans] } : process),
    });

    render(<WorkflowDetail manifest={large} />);
    expect(screen.getAllByRole("button", { name: /unlinked evidence orphan-/i })).toHaveLength(200);
    await userEvent.click(screen.getByRole("button", { name: /show 5 more unlinked runs/i }));
    expect(screen.getAllByRole("button", { name: /unlinked evidence orphan-/i })).toHaveLength(205);
  });

  it("uses sparse semantic red only for exact run error and exact failing step", () => {
    const { container } = render(<WorkflowDetail manifest={manifest()} />);
    const redTexts = Array.from(container.querySelectorAll(".status-error")).map((el) => el.textContent?.trim());
    expect(redTexts).toEqual(["✕", "boom: exact failing message", "2: submit"]);
    expect(screen.getByRole("button", { name: /WorkflowRun wr-new/i })).not.toHaveClass("status-error");
    const gatedRow = screen.getByRole("button", { name: /Manual approval gate evidence missing/i });
    expect(gatedRow).toHaveAttribute("data-gated", "true");
    expect(gatedRow).toHaveClass("status-gated");
  });

  it("keeps the evidence inspector calm with accessible focused tabs", async () => {
    render(<WorkflowDetail manifest={manifest()} />);

    expect(screen.getByRole("tablist", { name: "Evidence inspector sections" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");

    await userEvent.click(screen.getByRole("tab", { name: "Steps" }));
    expect(screen.getByRole("tabpanel", { name: "Steps" })).toHaveTextContent("prepare");
    expect(screen.getByRole("tabpanel", { name: "Steps" })).toHaveTextContent("submit");

    await userEvent.click(screen.getByRole("tab", { name: "I/O" }));
    expect(screen.getByRole("tabpanel", { name: "I/O" })).toHaveTextContent("/in.json");
    expect(screen.getByRole("tabpanel", { name: "I/O" })).toHaveTextContent("/out.json");

    await userEvent.click(screen.getByRole("tab", { name: "Versions" }));
    expect(screen.getByRole("tabpanel", { name: "Versions" })).toHaveTextContent("claude-sonnet");
    expect(screen.getByRole("tabpanel", { name: "Versions" })).toHaveTextContent("2026.7");

    await userEvent.click(screen.getByRole("tab", { name: "Findings" }));
    expect(screen.getByRole("tabpanel", { name: "Findings" })).toHaveTextContent("output is missing");
  });

  it("uses top-level enabled=false for amber gating while preserving historical health", () => {
    const gatedManifest = manifest({
      processes: manifest().processes.map((p) => p.process_id === "render" ? ({ ...p, enabled: false, status: "ok", runtime: { version: "20" } } as typeof p) : p),
    });
    render(<WorkflowDetail manifest={gatedManifest} />);

    const row = screen.getByRole("button", { name: /Render report evidence b2/i });
    expect(within(row).getByText("OK")).toBeInTheDocument();
    expect(within(row).getByText(/disabled/i)).toHaveClass("gated-chip");
    expect(row).toHaveAttribute("data-gated", "true");
  });

  it("renders CoverageStrip as compact process-stage orientation for the selected WorkflowRun", async () => {
    render(<WorkflowDetail manifest={manifest()} />);

    const strip = screen.getByLabelText("compact process-stage strip");
    expect(within(strip).queryByText(/wr-new/i)).not.toBeInTheDocument();
    expect(within(strip).getAllByTestId("coverage-stage").map((el) => el.textContent)).toEqual([
      expect.stringContaining("Anchor cron"),
      expect.stringContaining("Render report"),
      expect.stringContaining("Manual approval gate"),
    ]);
    expect(within(strip).getByRole("button", { name: "stage process anchor" })).toHaveClass("coverage-stage--error");
    expect(within(strip).getByRole("button", { name: "stage process anchor" })).toHaveAttribute("title", "Anchor cron stage failed");
    expect(within(strip).getByRole("button", { name: "stage process gate" })).toHaveClass("coverage-stage--gated");
    expect(within(strip).getByRole("button", { name: "stage process gate" })).toHaveClass("coverage-stage--missing");

    await userEvent.click(screen.getByRole("button", { name: /WorkflowRun wr-old/i }));
    expect(within(strip).getByRole("button", { name: "stage process render" })).toHaveClass("coverage-stage--not-reached");
  });

  it("reconciles same-count WorkflowRun ID changes on rerender by stable ID universe", () => {
    const { rerender } = render(<WorkflowDetail manifest={manifest()} />);
    expect(screen.getByText(/selection: wr-new \/ anchor \/ a2/i)).toBeInTheDocument();

    const next = manifest({
      workflow_runs: [
        { ...manifest().workflow_runs![0], workflow_run_id: "wr-rescanned" },
        { ...manifest().workflow_runs![1], workflow_run_id: "wr-old-rescanned" },
      ],
    });
    rerender(<WorkflowDetail manifest={next} />);

    expect(screen.getByText(/selection: wr-rescanned \/ anchor \/ a2/i)).toBeInTheDocument();
    expect(screen.getByText(/workflow-run-id changed/i)).toBeInTheDocument();
  });

  it("shows invalid definition and partial-scan banners and lists relevant findings in the inspector", async () => {
    const invalid = manifest({
      scanner_metadata: { ...manifest().scanner_metadata, partial: true },
      health_findings: [
        { finding_id: "invalid-def", type: "parse_error", severity: "critical", message: "YAML failed validation", path: "/cron/bad.md", process_id: "anchor", code: "INVALID_DEFINITION", pointer: "/jobs/0", next_action: "Fix the cron prompt definition and rescan." } as WorkflowManifest["health_findings"][number],
        { finding_id: "render-info", type: "attribution", severity: "info", message: "render attribution note", process_id: "render" },
      ],
    });

    render(<WorkflowDetail manifest={invalid} />);

    expect(screen.getByRole("alert", { name: /partial scan/i })).toHaveTextContent(/results may be incomplete/i);
    expect(screen.getByRole("alert", { name: /invalid definition/i })).toHaveTextContent("INVALID_DEFINITION");
    expect(screen.getByRole("alert", { name: /invalid definition/i })).toHaveTextContent("/cron/bad.md");
    expect(screen.getByRole("alert", { name: /invalid definition/i })).toHaveTextContent("/jobs/0");
    expect(screen.getByRole("alert", { name: /invalid definition/i })).toHaveTextContent(/Fix the cron prompt definition/i);
    await userEvent.click(screen.getByRole("tab", { name: "Findings" }));
    expect(screen.getByRole("heading", { name: /Relevant findings/i })).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: /Relevant findings/i })).getByText(/YAML failed validation/i)).toBeInTheDocument();
  });

  it("announces copy-path success and failure without opening anything", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<WorkflowDetail manifest={manifest()} />);
    await userEvent.click(screen.getByRole("button", { name: /copy evidence path/i }));
    expect(writeText).toHaveBeenCalledWith("/runs/a2.json");
    expect(await screen.findByRole("status")).toHaveTextContent("copied /runs/a2.json");

    writeText.mockRejectedValueOnce(new Error("denied"));
    await userEvent.click(screen.getByRole("button", { name: /copy evidence path/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(/could not copy/i);
  });
});

describe("App loading, empty, and error states", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows loading then empty workflow guidance", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue({ ok: true, json: async () => index([]) } as Response);
    render(<App />);
    expect(screen.getByText("loading…")).toBeInTheDocument();
    expect(await screen.findByText(/No workflows found in this profile/i)).toBeInTheDocument();
  });

  it("shows deterministic no-scan error state", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue({ ok: false, json: async () => ({ error: "index missing" }) } as Response);
    render(<App />);
    expect(await screen.findByRole("heading", { name: "No scan yet" })).toBeInTheDocument();
    expect(screen.getByText("index missing")).toBeInTheDocument();
  });

  it("shows manifest fetch errors instead of loading forever", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/index") return { ok: true, json: async () => index([{ workflow_id: "broken", name: "Broken", status: "error", definition_status: "confirmed", last_run_at: "2026-07-16T00:00:00Z", failing_process: null, missing_artifacts: 0, process_count: 1 }]) } as Response;
      if (url === "/api/workflow/broken") return { ok: false, json: async () => ({ error: "manifest missing" }) } as Response;
      throw new Error(`unexpected fetch ${url}`);
    });

    render(<App />);
    expect(await screen.findByRole("alert", { name: /workflow manifest error/i })).toHaveTextContent("manifest missing");
  });

  it("refetches the selected manifest when a rescan advances index.generated_at", async () => {
    const workflowIndex = [{ workflow_id: "wf-release", name: "Release", status: "error" as const, definition_status: "confirmed" as const, last_run_at: "2026-07-16T00:00:00Z", failing_process: "Anchor", missing_artifacts: 0, process_count: 1 }];
    const beforeIndex = index(workflowIndex);
    const afterIndex = { ...index(workflowIndex), generated_at: "2026-07-16T12:01:00Z" };
    let indexCalls = 0;
    let workflowCalls = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/index") return { ok: true, json: async () => (++indexCalls === 1 ? beforeIndex : afterIndex) } as Response;
      if (url === "/api/workflow/wf-release") return { ok: true, json: async () => (++workflowCalls === 1 ? manifest({ name: "Before rescan" }) : manifest({ name: "After rescan" })) } as Response;
      if (url === "/api/session-token") return { ok: true, json: async () => ({ token: "test" }) } as Response;
      if (url === "/api/trigger/scan") return { ok: true, json: async () => ({ ok: true }) } as Response;
      throw new Error(`unexpected fetch ${url}`);
    });

    render(<App />);
    expect(await screen.findByRole("heading", { name: "Before rescan" })).toBeInTheDocument();
    vi.useFakeTimers();
    try {
      fireEvent.click(screen.getByRole("button", { name: /Rescan profile/i }));
      await act(async () => { await Promise.resolve(); await Promise.resolve(); });
      await act(async () => { vi.advanceTimersByTime(1500); await Promise.resolve(); await Promise.resolve(); });
      await act(async () => { await Promise.resolve(); });
      expect(screen.getByRole("heading", { name: "After rescan" })).toBeInTheDocument();
      expect(workflowCalls).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });
});
