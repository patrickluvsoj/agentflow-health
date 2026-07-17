/* AUTO-GENERATED from /schema — run `pnpm gen:types`. Do not edit. */

export type ExternalRef = ExternalRef1 & {
  system: string;
  url_or_id?: string;
  id?: string;
  url?: string;
};
export type ExternalRef1 = {
  [k: string]: unknown;
};

/**
 * User-editable workflow truth: confirmed definitions and scanner proposals. Strict Draft 2020-12 schema.
 */
export interface WorkflowDefinition {
  workflow_id: string;
  name: string;
  summary?: string | null;
  status: "confirmed" | "proposed";
  source_system: "hermes_cron" | "hermes_chat" | "manual";
  owner?: string | null;
  primary_skill?: string | null;
  chat_process_id?: string | null;
  detached_sessions?: string[];
  process_ids: string[];
  anchor_process_id?: string | null;
  data_nodes: DataNode[];
  edges: Edge[];
  proposed_reason?: string[];
}
export interface DataNode {
  node_id: string;
  label: string;
  kind: "file" | "dir" | "json_state" | "document" | "config" | "external";
  path?: string | null;
  path_pattern?: string | null;
  external_ref?: ExternalRef;
  state: "exists" | "missing" | "stale" | "unverified" | "unknown";
  redacted: boolean;
}
export interface Edge {
  from: string;
  to: string;
}
