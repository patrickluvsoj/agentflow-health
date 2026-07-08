# agentflow-health — Hermes Agentic Workflow Debugger

A local flight recorder and debugger for Hermes agent workflows: pipeline graphs,
session traces, process versions, and error locations. Read-only against the
Hermes profile it observes.

Plan and decisions: `~/.gstack/projects/llmflow/ceo-plans/Hermes Agentic Workflow Debugger Design.md`

## Install (clone-and-run, decision E4)

```bash
uv sync
cd dashboard && pnpm install && pnpm build && cd ..
```

## Use

```bash
uv run agentflow-health scan --profile ~/.hermes/profiles/daily   # profile -> .agentflow-health/ manifests
uv run agentflow-health serve                                     # dashboard at http://127.0.0.1:4517 (localhost only)
uv run agentflow-health report                                    # redacted static HTML export
uv run agentflow-health summarize --process <id> --version v2     # on-demand AI change summary
```

Or `make scan serve report test`.

## How it works

```text
Hermes profile (read-only)                        .agentflow-health/   (Python CLI = single writer)
  cron/jobs.json ─────────────┐                     manifests/workflows/*.json   (schema v0.2)
  cron/output/<id>/*.md ──────┤  evidence           snapshots/  versions/  reports/
  ~/.hermes/sessions/*.json ──┤  precedence:        workflows/*.json  (definitions: proposed -> confirmed)
  run-records/<id>/*.json ────┘  records > legacy        │
                                                          ▼
                                          dashboard (localhost SPA, reads JSON only)
```

- **Workflows** are pipelines of processes (cron/skill/script) connected by data.
  The scanner proposes groupings from shared artifact paths; you confirm them by
  setting `"status": "confirmed"` in `.agentflow-health/workflows/<id>.json`.
- **Run history** comes from multiple evidence sources — `no_agent` crons write no
  session files; their per-run records live in `cron/output/`. Conforming
  run-records (schema/run-record.schema.json) take precedence when producers
  adopt the standard.
- **Privacy**: session content is derived + redacted at scan time; raw
  transcripts never leave `~/.hermes`, exports contain no secrets, and AI
  summaries redact diffs before anything reaches an LLM.
- **Types**: TS types are generated from `/schema` (`make gen-types`);
  `make check-types` fails when stale.

## Tests

```bash
uv run pytest                                  # 57 tests incl. redact-before-LLM gate
uv run python evals/summarize/run_eval.py      # offline eval harness (--live for real model)
```
