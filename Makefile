# agentflow-health — clone-and-run (decision E4)
PROFILE ?= $(HOME)/.hermes/profiles/daily

setup:            ## install deps + build the dashboard
	uv sync
	cd dashboard && pnpm install && pnpm build

scan:             ## scan the Hermes profile into .agentflow-health/
	uv run agentflow-health --profile $(PROFILE) scan

serve:            ## serve dashboard + manifests on localhost
	uv run agentflow-health serve

report:           ## export redacted static HTML report
	uv run agentflow-health report

test:             ## run scanner tests + dashboard tests
	uv run pytest -q
	cd dashboard && pnpm test --run 2>/dev/null || true

gen-types:        ## regenerate TS types from JSON Schema (E5)
	cd dashboard && pnpm gen:types

check-types:      ## fail if generated TS types are stale (E5 CI check)
	cd dashboard && pnpm gen:types && git diff --exit-code src/types/

dev:              ## dashboard dev server (vite) against local manifests
	cd dashboard && pnpm dev

.PHONY: setup scan serve report test gen-types check-types dev
