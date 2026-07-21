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

test:             ## run scanner tests + dashboard tests + production build + type drift gate
	env -u PYTHONPATH -u VIRTUAL_ENV uv run pytest -q
	cd dashboard && pnpm exec vitest run
	cd dashboard && pnpm build
	$(MAKE) check-types

gen-types:        ## regenerate TS types from JSON Schema (E5)
	cd dashboard && pnpm gen:types

check-types:      ## fail if generated TS types are stale (E5 CI check)
	@tmp="$$(mktemp -d)"; trap 'rm -rf "$$tmp"' 0; \
	  cp -R dashboard/src/types "$$tmp/types"; \
	  cd dashboard && pnpm gen:types; cd ..; \
	  diff -ru "$$tmp/types" dashboard/src/types

dev:              ## dashboard dev server (vite) against local manifests
	cd dashboard && pnpm dev

.PHONY: setup scan serve report test gen-types check-types dev
