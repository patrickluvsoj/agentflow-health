/* AUTO-GENERATED from /schema — run `pnpm gen:types`. Do not edit. */

/**
 * E1 standard run-record contract. Producers (workflow scripts) write one JSON per run to ~/.hermes/profiles/<p>/run-records/<process-id>/<run-id>.json. Read-only to the scanner.
 */
export interface RunRecord {
  schema_version: "0.1";
  run_id: string;
  process_id: string;
  started_at: string;
  ended_at?: string | null;
  status: "ok" | "error" | "running";
  steps?: {
    name: string;
    status: "ok" | "error" | "unknown";
    duration_s?: number | null;
    detail?: string | null;
  }[];
  error?: {
    message?: string;
    failing_step?: string | null;
  } | null;
  inputs?: string[];
  outputs?: string[];
  model?: string | null;
  toolsets?: string[];
}
