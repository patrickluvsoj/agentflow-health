/* AUTO-GENERATED from /schema — run `pnpm gen:types`. Do not edit. */

export type SessionTrace = {
  steps?: {
    index: number;
    kind?: "tool_call" | "message" | "script" | "unknown";
    name: string;
    status: "ok" | "error" | "unknown";
    duration_s?: number | null;
    detail?: string | null;
    redacted?: boolean;
  }[];
  failing_step_index?: number | null;
  badges?: ("delegation" | "kanban")[];
  message_count?: number | null;
  model?: string | null;
} & SessionTrace1;
export type SessionTrace1 = {
  steps?: {
    index: number;
    kind?: "tool_call" | "message" | "script" | "unknown";
    name: string;
    status: "ok" | "error" | "unknown";
    duration_s?: number | null;
    detail?: string | null;
    redacted?: boolean;
  }[];
  failing_step_index?: number | null;
  badges?: ("delegation" | "kanban")[];
  message_count?: number | null;
  model?: string | null;
} | null;

export interface WorkflowManifest {
  schema_version: "0.3";
  workflow_id: string;
  name: string;
  summary?: string | null;
  source_system: "hermes_cron" | "hermes_chat" | "manual";
  definition_status?: "confirmed" | "proposed" | "single";
  status: "error" | "warning" | "unknown" | "ok";
  owner?: string | null;
  anchor_process_id?: string | null;
  primary_skill?: string | null;
  processes: Process[];
  data_nodes: DataNode[];
  edges: Edge[];
  workflow_runs?: WorkflowRun[];
  health_findings: HealthFinding[];
  what_changed?: {} | null;
  last_known_good?: {} | null;
  scanner_metadata: ScannerMetadata;
}
export interface Process {
  process_id: string;
  type: "cron" | "skill" | "script" | "stage";
  name: string;
  role?: "source" | "transform" | "controller" | "worker" | "producer" | "submitter" | "monitor";
  status: "error" | "warning" | "unknown" | "ok" | "never_run";
  enabled?: boolean | null;
  gating?: {} | null;
  evidence_contract?: EvidenceContract;
  schedule?: string | null;
  next_run_at?: string | null;
  definition_refs: DefinitionRef[];
  referenced_skills?: SkillRef[];
  runtime?: {};
  current_version?: string | null;
  versions?: VersionRecord[];
  runs: ProcessRun[];
  conforming?: boolean;
}
export interface EvidenceContract {
  source: "run_record";
}
export interface DefinitionRef {
  kind: "skill" | "script" | "cron_prompt" | "config";
  path: string | null;
  exists: boolean | null;
  hash?: string | null;
  version_label?: string | null;
}
export interface SkillRef {
  name: string;
  path?: string | null;
  exists?: boolean | null;
  version?: string | null;
}
export interface VersionRecord {
  version: string;
  hash: string;
  detected_at: string;
  semver_label?: string | null;
  diff?: string | null;
  diff_stat?: string | null;
  ai_summary?: string | null;
  ai_semver_suggestion?: string | null;
  ai_model?: string | null;
  ai_generated_at?: string | null;
}
export interface ProcessRun {
  run_id: string;
  process_id: string;
  started_at?: string | null;
  ended_at?: string | null;
  status: "ok" | "error" | "unknown" | "running";
  application_key?: string | null;
  correlation?: {
    [k: string]: string;
  } | null;
  phase?: string | null;
  artifacts?: ArtifactRef[];
  error?: {
    message?: string;
    failing_step_index?: number | null;
  } | null;
  evidence: {
    source: "run_record" | "session" | "cron_output" | "cron_state" | "state_file";
    path?: string | null;
    legacy?: boolean;
  };
  trace?: SessionTrace;
  io?: {
    inputs?: ArtifactObservation[];
    outputs?: ArtifactObservation[];
  };
}
export interface ArtifactRef {
  kind: "resume_lineage" | "evidence_map" | "job_description" | "pdf" | "registry" | "generic";
  path: string;
  sha256: string;
  schema_version: string;
}
export interface ArtifactObservation {
  path: string;
  exists?: boolean | null;
  redacted?: boolean;
}
export interface DataNode {
  node_id: string;
  label: string;
  kind: "file" | "dir" | "json_state" | "document" | "external" | "config";
  path?: string | null;
  path_pattern?: string | null;
  external_ref?: {} | null;
  state: "exists" | "missing" | "stale" | "unverified" | "unknown";
  size?: number | null;
  mtime?: string | null;
  redacted?: boolean;
}
export interface Edge {
  from: string;
  to: string;
  provenance: "definition" | "legacy_definition" | "inferred" | "runtime";
  confidence: "high" | "medium" | "low" | "unknown";
  direction_status: "confirmed" | "inferred" | "unresolved";
}
export interface WorkflowRun {
  workflow_run_id: string;
  anchor_process_id: string;
  anchor_run_id: string;
  status: "ok" | "error" | "in_progress" | "broken" | "unknown";
  started_at?: string | null;
  ended_at?: string | null;
  links: {
    process_id: string;
    run_id?: string | null;
    link: "anchor" | "linked" | "assumed" | "missing";
  }[];
}
export interface HealthFinding {
  finding_id: string;
  type:
    | "missing_source"
    | "parse_error"
    | "missing_artifact"
    | "stale_artifact"
    | "missing_definition"
    | "non_conforming_process"
    | "definition_drift"
    | "definition_invalid"
    | "definition_coverage_gap"
    | "attribution"
    | "partial_scan"
    | "security"
    | "never_run"
    | "legacy_naive_timestamp"
    | "invalid_timestamp";
  severity: "critical" | "warning" | "info";
  message: string;
  path?: string | null;
  process_id?: string | null;
  code?: string | null;
  pointer?: string | null;
  expected?: string | null;
  got?: string | null;
  next_action?: string | null;
}
export interface ScannerMetadata {
  scanner_version: string;
  scanned_at: string;
  profile_path: string;
  connector?: string;
  partial?: boolean;
  evidence_reused?: number | null;
  evidence_derived?: number | null;
  redactions_applied?: number | null;
  profile_theme?: string | null;
}
