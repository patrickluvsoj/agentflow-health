// Read-only JSON consumption + token-authed trigger endpoints (E3/D14).
import type { WorkflowManifest } from "./types/manifest";

export interface IndexWorkflow {
  workflow_id: string;
  name: string;
  status: "error" | "warning" | "unknown" | "ok";
  definition_status: "confirmed" | "proposed" | "single";
  failing_process: string | null;
  last_run_at: string | null;
  missing_artifacts: number;
  process_count: number;
}

export interface ScanIndex {
  generated_at: string;
  scanner_version: string;
  profile_path: string;
  profile_theme: string | null;
  partial: boolean;
  evidence_reused: number;
  evidence_derived: number;
  redactions_applied: number;
  attribution: {
    total_chat_sessions: number;
    attributed: number;
    unattributed: number;
    per_workflow: Record<string, number>;
  };
  workflows: IndexWorkflow[];
}

let sessionToken: string | null = null;

export async function fetchIndex(): Promise<ScanIndex> {
  const r = await fetch("/api/index");
  if (!r.ok) throw new Error((await r.json()).error ?? `HTTP ${r.status}`);
  return r.json();
}

export async function fetchWorkflow(id: string): Promise<WorkflowManifest> {
  const r = await fetch(`/api/workflow/${encodeURIComponent(id)}`);
  if (!r.ok) throw new Error((await r.json()).error ?? `HTTP ${r.status}`);
  return r.json();
}

async function token(): Promise<string> {
  if (!sessionToken) {
    const r = await fetch("/api/session-token");
    sessionToken = (await r.json()).token;
  }
  return sessionToken!;
}

export async function triggerScan(): Promise<{ ok?: boolean; error?: string; status?: string }> {
  const r = await fetch("/api/trigger/scan", {
    method: "POST",
    headers: { "X-AFH-Token": await token() },
  });
  return r.json();
}

export async function triggerSummarize(processId: string, version: string):
  Promise<{ ok: boolean; summary?: string; semver_bump?: string; model?: string; error?: string }> {
  const r = await fetch("/api/trigger/summarize", {
    method: "POST",
    headers: { "X-AFH-Token": await token(), "Content-Type": "application/json" },
    body: JSON.stringify({ process_id: processId, version }),
  });
  return r.json();
}
