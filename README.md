# agentflow-health — Hermes Agentic Workflow Debugger

A local **flight recorder and debugger for AI agent workflows**. It scans a
[Hermes Agent](https://github.com/NousResearch/Hermes-Agent) profile read-only,
reconstructs every workflow — what ran, what it depended on, what it produced,
what failed, and what changed — and serves a dashboard where the failure, its
history, and the next debugging step are visible in seconds.

![agentflow-health dashboard](docs/screenshot.png)

## Why

Agent workflows sprawl. A single weekly pipeline can span cron definitions,
skill prompts, preflight scripts, intermediate JSON state, generated documents,
and publish targets — and when it breaks at 8am, the operational graph lives in
your memory, not on a screen. `agentflow-health` makes the hidden build graph
visible:

> What ran? Why? Which skill/prompt/script/model did it use? What inputs did it
> consume? What did it produce? What failed, where exactly, and what changed
> since the last good run?

It **observes** existing workflows. It never modifies the profile it scans, it
runs entirely on your machine, and every value in the UI is backed by scanned
evidence or explicitly marked `unknown` — no fake dashboard filler.

## Core features

- **Pipeline graph** — workflows render as processes (`⏱ CRON` / `◈ SKILL` /
  `⌘ SCRIPT`) connected by data nodes (files, dirs, JSON state, documents,
  external systems). The failed node glows; never-run processes render dashed;
  inferred links are dashed and labeled `assumed`, never presented as fact.
- **Failure-first triage** — opening a failed workflow pre-selects the failed
  process with its card open at the error: exact error text, last-known-good
  baseline, and concrete next debugging steps (which script to open, which
  skill prompt to review).
- **Run history from real evidence** — Hermes stores run truth in several
  places; the scanner reads all of them, tags every run with its evidence
  source, and merges duplicates that share a start minute (richest source
  wins; sources that logged different timestamps for the same run can still
  appear once each):
  1. **Standard run records** (`run-records/<process-id>/*.json`, see below) —
     richest: steps, durations, declared inputs/outputs
  2. **Session files** (`~/.hermes/sessions/session_cron_<id>_*.json`) — full
     step traces with tool calls for agentic runs
  3. **Cron output records** (`<profile>/cron/output/<id>/*.md`) — one per run,
     including `no_agent` crons that write no session files
  4. **Cron state** (`jobs.json`) — last run only
- **Workflow runs & lineage** — cross-process runs are chained per your defined
  data edges: "this Friday analysis consumed that Sunday scout output." Runs
  can be `ok`, `error`, `in_progress` (a downstream process has never run yet),
  or `broken` (upstream failed, downstream starved). A run-picker steps through
  history; the graph shape never changes between runs — only statuses and data.
- **Version history per process** — definition files (skill prompts and
  scripts) are content-hashed every scan; changes create version records with
  stored diffs. Skill semver frontmatter labels versions when present.
- **On-demand AI change summaries** — a "Summarize changes" button explains a
  diff in plain language and suggests a semver bump. Diffs pass the redaction
  policy **before** anything reaches an LLM; the model id and timestamp are
  recorded. No background LLM calls, ever.
- **What changed since last known good** — snapshots track definition hashes
  and artifact states; when a workflow breaks, see exactly which files changed
  and which artifacts appeared/vanished since it last worked.
- **Grouping proposals** — the scanner proposes workflow groupings by detecting
  shared artifact paths across processes; you confirm or edit them. The scanner
  never overwrites an existing definition file. Ungrouped processes still
  appear as single-process workflows, so nothing is invisible.
- **Chat-session attribution** — chat-triggered workflows (no cron) are matched
  by their distinctive primary skill, with a hit-rate report and a detach list
  for false positives.
- **Redaction & privacy by default** — one redaction policy (secret-pattern
  and entropy heuristics plus a sensitive-path denylist) is applied when traces
  and run errors are ingested and to stored diffs — always before anything
  reaches an LLM. Raw transcripts never leave `~/.hermes`; redacted steps keep
  their position, tool name, and duration so error location stays usable.
  Static HTML exports reuse the already-redacted data, escape everything, and
  contain no raw diffs or session content.
- **Hermes-native theming** — the dashboard follows the scanned profile's
  Hermes theme (Teal, Midnight, Ember, Mono) via vendored tokens.
- **Keyboard triage** — Tab into the graph; `←`/`→` walk the pipeline
  upstream/downstream, `↑`/`↓` cycle through nodes, `E` jumps to the failed
  node, `Enter` opens its panel.

## Requirements

- [uv](https://docs.astral.sh/uv/) (Python 3.11+ managed automatically)
- Node 20+ and [pnpm](https://pnpm.io/) (dashboard build only)
- A Hermes Agent profile to scan (default `~/.hermes/profiles/daily`)

## Install

```bash
git clone https://github.com/patrickluvsoj/agentflow-health.git
cd agentflow-health
make setup        # = uv sync + pnpm install + pnpm build
```

The local preflight checks the selected profile, schemas, output-store path,
and dashboard build before the first scan:

```bash
uv run agentflow-health doctor --profile ~/.hermes/profiles/daily
```

## Run

```bash
# 1. Scan the profile into versioned JSON manifests under .agentflow-health/
uv run agentflow-health scan --profile ~/.hermes/profiles/daily

# 2. Serve the dashboard (localhost only); --open is opt-in
uv run agentflow-health serve --open   # -> http://127.0.0.1:4517
```

Other commands:

```bash
uv run agentflow-health report                                    # redacted static HTML export
uv run agentflow-health summarize --process <id> --version v2    # AI change summary for one version
uv run agentflow-health scan --full                              # bypass the evidence cache
uv run agentflow-health validate-definition <draft.json>         # strict source-definition check
uv run agentflow-health validate-definition <draft.json> --diff-against <current.json>
uv run agentflow-health scaffold --workflow-id <id> --crons <id,id> --dry-run
uv run agentflow-health --version                                # package + schema versions
```

`doctor`, `scan`, `validate-definition`, and `scaffold` accept `--json` for a
stable, local-only command envelope. Validation exits `0` for valid input
(warnings are allowed), `1` for invalid input, and `2` for CLI usage errors.
`scaffold` exits `1` when required source inventory is unavailable or unsafe and
exits `3` when an apply is blocked by target drift, malformed existing content,
or the rich-stage evidence gate. Nonzero validation or scaffold exits never
write the output store.

Flags accepted by every command (before or after the subcommand):
`--profile <dir>` (default `~/.hermes/profiles/daily`), `--sessions-dir <dir>`
(default `~/.hermes/sessions`), `--out <dir>` (default `./.agentflow-health`).
`serve` also takes `--port` (default `4517`).

Makefile shortcuts: `make scan serve report test` (override the profile with
`make scan PROFILE=~/.hermes/profiles/other`).

Troubleshooting: if the dashboard says "No workflows found", check the profile
path — a missing or mistyped `--profile` doesn't fail; it produces an empty
**PARTIAL** scan (the scanner prints a warning and the footer shows the
partial badge).

### Safe automated scaffolding

Use `scaffold` to turn an explicit set of profile cron IDs into a deterministic,
strictly validated proposed definition. Dry-run is mandatory before apply in the
operator workflow and never mutates the profile or output store:

```bash
# Review a cron/data candidate, provenance, unresolved edges, unified diff,
# rich-stage gate status, and precondition digest.
uv run agentflow-health scaffold \
  --profile ~/.hermes/profiles/daily \
  --out .agentflow-health \
  --workflow-id industry-analysis-blog-post \
  --crons 0b0df9eb6439,c01f82012dd3,d8f4c31b7a90 \
  --dry-run --json

# Apply a new/proposed definition after review.
uv run agentflow-health scaffold \
  --profile ~/.hermes/profiles/daily \
  --out .agentflow-health \
  --workflow-id my-workflow \
  --crons <id,id,...> \
  --apply --json

# Updating a confirmed definition requires the exact SHA-256 returned by the
# fresh dry-run. A missing or stale digest exits 3 and writes nothing.
uv run agentflow-health scaffold \
  --profile ~/.hermes/profiles/daily \
  --out .agentflow-health \
  --workflow-id industry-analysis-blog-post \
  --crons 0b0df9eb6439,c01f82012dd3,d8f4c31b7a90 \
  --apply --expect-digest <sha256-from-dry-run> --json
```

Optional repeatable selectors are `--script <profile-relative-path>`,
`--skill <name>`, and `--state-root <path>`. The generator reuses the proposal
engine's shared-path evidence, labels selected paths and inferred edges with
provenance/confidence, and leaves unproven direction as `unresolved`. Unknown
cron IDs are warnings and are not invented into membership. Missing, malformed,
or unreadable cron inventory fails closed with exit `1`; cron-owned script refs
must resolve to an existing regular file inside the selected profile's `scripts/`
directory, so missing/non-regular targets, traversal, absolute paths, and escaping
symlinks are rejected before source inspection.

Script/skill selectors can suggest declared internal stages during dry-run.
Applying those richer suggestions is blocked wholesale (exit `3`, zero writes)
until one shipped non-LinkedIn fixture independently proves every rich-stage
criterion around one declared non-monitor stage and its valid v0.2 record:
stage-connected provenance-aware confirmed/unresolved edges and a record artifact
bound to a redacted data node (or strict resume-lineage artifact). The tool never
silently writes a reduced cron-only definition.

## Configuration

### Defining a workflow (workflow definition file)

A **workflow** is a pipeline of processes connected by data. Out of the box,
every cron in the profile appears as its own single-process workflow. To group
processes into a real pipeline — and unlock cross-process lineage, workflow
runs, and the full graph — you define the workflow in a JSON file under
`.agentflow-health/workflows/<workflow_id>.json`.

Three ways to get one:

1. **Use the safe scaffolder.** Run `scaffold --dry-run`, review membership,
   provenance, unresolved direction, diff, and digest, then explicitly apply.
2. **Confirm a proposal.** `scan` detects processes that share artifact paths
   and writes `proposed-*.json` files into `.agentflow-health/workflows/`.
   Review one, fix the edges/direction (proposals connect every member to every
   shared artifact because direction isn't provable), set
   `"status": "confirmed"`, and ideally rename the file and `workflow_id` off
   the `proposed-` prefix.
3. **Write one by hand** (a proposal is just a starting point — the file format
   is the same).

> Definition files must be **strict JSON** — no comments, no trailing commas,
> and no unknown fields. Run `agentflow-health validate-definition <path>`
> before rescanning. Invalid confirmed definitions stay visible as error
> workflow shells with a source path, JSON pointer, stable `AFH-DEF-*` code,
> and next action; they cannot disappear and leave misleading healthy singles.

A complete example — a three-cron pipeline where a scout maintains a watchlist,
an analysis cron writes a note, and a publish gate validates it:

```json
{
  "workflow_id": "industry-analysis-blog-post",
  "name": "Industry Analysis Blog Post",
  "summary": "Scout maintains the watchlist; the MWF analysis cron writes a note; the gate publishes it.",
  "status": "confirmed",
  "source_system": "hermes_cron",
  "anchor_process_id": null,
  "primary_skill": null,

  "process_ids": ["0b0df9eb6439", "c01f82012dd3", "d8f4c31b7a90"],

  "data_nodes": [
    {
      "node_id": "data-watchlist",
      "label": "industry-watchlist.json",
      "kind": "json_state",
      "path": "/Users/you/.hermes/scripts/industry-watchlist.json",
      "state": "unknown",
      "redacted": false
    },
    {
      "node_id": "data-note-dir",
      "label": "Investment analysis notes",
      "kind": "dir",
      "path": "/Users/you/Documents/Obsidian Vault/Investment analysis",
      "state": "unknown",
      "redacted": false
    },
    {
      "node_id": "data-knowledge-os",
      "label": "Knowledge OS publish",
      "kind": "external",
      "external_ref": { "system": "knowledge-os", "url_or_id": "/Users/you/Code/knowledge-os" },
      "state": "unverified",
      "redacted": false
    }
  ],

  "edges": [
    { "from": "0b0df9eb6439", "to": "data-watchlist" },
    { "from": "data-watchlist", "to": "c01f82012dd3" },
    { "from": "c01f82012dd3", "to": "data-note-dir" },
    { "from": "data-note-dir", "to": "d8f4c31b7a90" },
    { "from": "d8f4c31b7a90", "to": "data-knowledge-os" }
  ],

  "detached_sessions": []
}
```

Field by field:

- **`workflow_id`** — file name and stable id; **`name`** / **`summary`** —
  what the dashboard shows.
- **`status`** — `"proposed"` until you confirm; only `"confirmed"`
  definitions group processes (and only confirmed ones get chat attribution).
- **`source_system`** — `hermes_cron` | `hermes_chat` | `manual` (labeling).
- **`process_ids`** — Hermes cron job ids (find them in the dashboard's
  single-process workflows, or in `<profile>/cron/jobs.json`).
- **`data_nodes`** — the data flowing between processes. `kind` is one of
  `file | dir | json_state | document | config | external`. The scanner fills
  `state`: `exists` | `missing` | `stale` (untouched >14 days) | `unknown`;
  `external` nodes stay `unverified` and render dashed.
- **`edges`** — data-flow direction between process ids and `node_id`s.
  Edges are what lineage uses to chain runs, so direction matters.
- **`anchor_process_id`** — pins which process counts as "one run of the
  workflow". Leave `null` for the default (terminal process; if it has never
  run, the latest process in the chain that has).
- **`detached_sessions`** — chat session *filenames* to exclude after a
  false-positive attribution; survives rescans.
- **Chat-triggered workflows** (no cron): set `"source_system": "hermes_chat"`
  and `"primary_skill": "<skill-name>"`. Attribution is a plain substring
  match of the skill name over each chat session file (first 2 MB), so pick
  the distinctive, workflow-unique skill — a shared toolset skill like
  `google-workspace` would match everything. Optionally set
  `"chat_process_id"` to name the synthetic process.

Rescan after editing — the workflow moves out of the Proposed section and
renders as a pipeline. Note: `.agentflow-health/` is your local state (it is
gitignored in this repo) — back up confirmed definitions, or point `--out` at
a directory you version yourself.

### The run-record standard (optional, for your own scripts)

Legacy evidence works with zero setup. But workflow scripts can opt into a
richer contract: write one JSON per run to
`<profile>/run-records/<process-id>/<run-id>.json` matching
[`schema/run-record.schema.json`](schema/run-record.schema.json):

```json
{
  "schema_version": "0.1",
  "run_id": "scout-20260705",
  "process_id": "0b0df9eb6439",
  "started_at": "2026-07-05T20:01:17",
  "ended_at": "2026-07-05T20:02:00",
  "status": "ok",
  "steps": [
    { "name": "load_watchlist", "status": "ok", "duration_s": 1.2 },
    { "name": "validate_tickers", "status": "ok", "duration_s": 8.4 }
  ],
  "error": null,
  "inputs": ["/Users/you/.hermes/scripts/industry-watchlist.json"],
  "outputs": ["/Users/you/.hermes/scripts/industry-watchlist.json"]
}
```

Conforming runs get step-level traces regardless of how the process executes.
Declared **outputs** upgrade lineage links from `assumed` to `linked` — the
record's `outputs` must contain the exact path string of the connecting data
node's `path` (`inputs` are recorded and shown in I/O but don't affect link
status). Processes that have run but emit no records surface an informational
"non-conforming" finding; records that exist but fail schema validation
surface as warnings.

### LLM credentials (only for "Summarize changes")

Checked in order: `ANTHROPIC_API_KEY` env var → `~/.gstack/openai.json`
(`{"api_key": "..."}`) → `OPENAI_API_KEY` env var. Without credentials the
button fails with a clear error and the raw diff stays available — summaries
are strictly optional.

## Using the dashboard

- **Sidebar** groups workflows by health — Errors, Warnings, Unknown/Never-run,
  then collapsed Healthy and Proposed. Rollup precedence is strict: any failed
  process makes the whole workflow ERROR.
- **Run picker** (◂ ▸) steps through workflow runs; node statuses and per-run
  I/O update, the graph shape doesn't.
- **Click a process node** (or press `Enter` on it) to open its panel:
  **Overview** (status, schedule, runtime, definition paths with copy buttons,
  referenced skills, next steps) · **Steps** (trace with the failing step
  highlighted; redacted steps show `redacted — open locally` but keep
  structure) · **I/O Data** · **Versions** (diffs + Summarize) · **Findings**.
  Data nodes show their state and path inline on the node and in I/O Data.
- **Disclosure rows** below the panel: Sessions (errors + latest by default,
  expandable to all), Versions, Findings, What changed since last known good.
- **Footer** shows exactly what the scanner did: profile path, scan time,
  evidence reused/derived, attribution counts, redactions applied — and a
  **Rescan** button (disabled while a scan runs; concurrent triggers are
  rejected, not queued).
- **Keyboard**: Tab into the graph → `←`/`→` upstream/downstream, `↑`/`↓`
  cycle nodes, `E` jump to the failure, `Enter` open the panel.

Everything is served on `127.0.0.1` only. The Rescan/Summarize endpoints
require a per-session token plus a same-origin check, so a random webpage
can't trigger scans or LLM spend against your localhost.

## Development

```bash
uv run pytest                                 # scanner tests (incl. the redact-before-LLM gate)
uv run python evals/summarize/run_eval.py     # summarize eval harness (offline; --live hits the real model)
make gen-types                                # regenerate dashboard TS types from /schema
make check-types                              # fail if generated types are stale
make dev                                      # vite dev server with /api proxied to :4517
```

Repo layout: `schema/` (JSON Schema source of truth — manifest/definition v0.3 +
strict run-record v0.1/v0.2 contracts) · `scanner/` (Python: scanners, evidence readers, lineage,
versions, redaction, CLI) · `dashboard/` (React + React Flow SPA; types
generated from schema) · `evals/` (golden-diff fixtures for the summarizer).

Architecture rule worth knowing before contributing: **the Python CLI is the
single writer** of `.agentflow-health/`. The dashboard reads generated JSON and
triggers CLI subprocesses — it never writes the store or calls LLMs itself.

## Upgrade and rollback

Strict source definitions, workflow regrouping, and output-store rollback are
covered in [`docs/upgrade-and-rollback.md`](docs/upgrade-and-rollback.md).
Contributor setup and privacy rules are in [`CONTRIBUTING.md`](CONTRIBUTING.md).

## What's next

Roughly in order:

- **Definition editing in the UI** — an accept-proposal button and edge editor,
  so confirming a workflow doesn't require editing JSON.
- **Intra-session pipelines** — rendering skills chained *inside* one session
  as sub-processes in a labeled container (the data model already supports it).
- **Modern Hermes session evidence** — add a reader only after the authoritative
  current session-store/API contract and sanitized fixtures are reviewed.
- **Cron-config versioning** — version records currently cover skill prompts
  and scripts; cron prompt/schedule changes should get diffs too.
- **Scan progress streaming** — live progress in the dashboard during rescans
  instead of poll-until-fresh.
- **Accessibility audit** — numeric WCAG contrast verification across all four
  Hermes themes.
- **Packaging** — `uv tool install` / Homebrew once the interface settles.
- **Beyond Hermes** — the manifest schema already carries `source_system` and
  per-connector scanner metadata; other agent runtimes become additional
  connectors that emit the same manifests.
- **Improvement memory** — the longer-term thesis: not just "what failed" but
  whether workflows are getting more reliable over time — run-history trends,
  eval deltas on prompt changes, and regression tracking against
  last-known-good.

## License

[MIT](LICENSE)
