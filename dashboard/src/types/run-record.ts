/* AUTO-GENERATED from /schema — run `pnpm gen:types`. Do not edit. */

/**
 * Generic run-record contract. Producers write one JSON per run to ~/.hermes/profiles/<p>/run-records/<process-id>/<run-id>.json. Read-only to the scanner.
 */
export type RunRecord = RunRecord01 | RunRecord02;
export type Error = {
  message?: string;
  failing_step?: string | null;
} & Error1;
export type Error1 = {
  message?: string;
  failing_step?: string | null;
} | null;
export type SafePath = string;
export type Sha256 = string;

export interface RunRecord01 {
  schema_version: "0.1";
  run_id: string;
  process_id: string;
  started_at: string;
  ended_at?: string | null;
  status: "ok" | "error" | "running";
  steps?: Step[];
  error?: Error;
  inputs?: string[];
  outputs?: string[];
  model?: string | null;
  toolsets?: string[];
}
export interface Step {
  name: string;
  status: "ok" | "error" | "unknown";
  duration_s?: number | null;
  detail?: string | null;
}
export interface RunRecord02 {
  schema_version: "0.2";
  run_id: string;
  process_id: string;
  started_at: string;
  ended_at?: string | null;
  status: "ok" | "error" | "running";
  application_key?: string;
  correlation?: Correlation;
  phase: "source" | "transform" | "apply" | "submit" | "evaluate" | "monitor" | "unknown";
  artifacts: ArtifactRef[];
}
export interface Correlation {
  application_key?: string;
  external_id?: string;
  workflow_run_id?: string;
}
export interface ArtifactRef {
  kind: "resume_lineage" | "evidence_map" | "job_description" | "pdf" | "registry" | "generic";
  path: SafePath;
  sha256: Sha256;
  schema_version: string;
}
