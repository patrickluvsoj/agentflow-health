/* AUTO-GENERATED from /schema — run `pnpm gen:types`. Do not edit. */

export type SafePath = string;
export type Sha256 = string;

/**
 * Strict metadata-only resume lineage artifact. No resume, JD, answers, cookies, OAuth, request, or browser-storage body content is permitted.
 */
export interface ResumeLineage {
  schema_version: "0.1";
  application_key: string;
  source_master: SourceMaster;
  job_description: PathHash;
  evidence_map: PathHash;
  positioning: Positioning;
  google_doc: GoogleDoc;
  pdf: Pdf;
  registry: PathHash;
  evaluation: Evaluation;
  failure: Failure;
  generated_at: string;
  verified_at: string | null;
}
export interface SourceMaster {
  id: string;
  name: string;
}
export interface PathHash {
  path: SafePath;
  sha256: Sha256;
}
export interface Positioning {
  role: string | null;
  company: string | null;
  level: string | null;
  location: string | null;
}
export interface GoogleDoc {
  id_or_url_safe_identifier: string;
}
export interface Pdf {
  path: SafePath;
  sha256: Sha256;
  page_count: number;
}
export interface Evaluation {
  score: number | null;
  status: "pass" | "fail" | "warning" | "not_run";
}
export interface Failure {
  code: string | null;
}
