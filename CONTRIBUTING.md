# Contributing to agentflow-health

Thanks for improving the Hermes Agentic Workflow Debugger. The project is local-first and evidence-first: the scanner reads a Hermes profile without mutating it, generated manifests contain only redacted metadata, and the dashboard never becomes a second writer.

## Set up

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 20+, and pnpm.

```bash
make setup
```

Before debugging a real profile, run the preflight and keep scan/serve pointed at the same output store:

```bash
uv run agentflow-health doctor --profile ~/.hermes/profiles/daily
uv run agentflow-health scan --profile ~/.hermes/profiles/daily
uv run agentflow-health serve --open
```

## Make changes safely

- Treat `schema/*.schema.json` as the source of truth. Regenerate TypeScript types; never hand-edit `dashboard/src/types/`.
- Keep generated `.agentflow-health/manifests/`, reports, caches, and live Hermes profile data out of commits. Only intentionally allowlisted, portable confirmed definitions under `.agentflow-health/workflows/` may be tracked; tests must use synthetic or sanitized fixtures.
- Never add raw transcripts, application answers, resume/JD body text, cookies, OAuth material, browser storage, request bodies, or URL query/fragment values to fixtures, manifests, screenshots, or reports.
- Keep the Python CLI as the only writer of the output store. Dashboard code may read manifests and call protected localhost trigger endpoints only.
- Invalid or partial evidence must remain visible as an error, warning, unknown, or unlinked item. Do not make a failing definition disappear into apparently healthy single-process workflows.
- Confirmed workflow definitions are user authority. No proposal or scaffold may overwrite one silently.

## Test

Run the complete local gate from the repository root:

```bash
make test
```

The gate must include scanner pytest, real dashboard Vitest tests, the dashboard production build, and generated-type drift. A missing Vitest suite is a failure, not a pass.

Focused commands:

```bash
env -u PYTHONPATH -u VIRTUAL_ENV uv run pytest -q
cd dashboard
pnpm exec vitest run
pnpm build
pnpm gen:types
git diff --exit-code -- src/types/
```

For UI changes, also scan a sanitized or local profile, serve the production dashboard, and verify keyboard selection, exact error evidence, redacted states, and responsive layouts in a real browser.

## Pull requests

Explain:

1. the user-visible behavior changed;
2. schemas or compatibility boundaries affected;
3. privacy/security impact;
4. exact test and browser commands run;
5. any profile-owned producer tests that were run separately from this repository.

Use concise conventional subjects such as `feat:`, `fix:`, `test:`, `docs:`, or `chore:`.
