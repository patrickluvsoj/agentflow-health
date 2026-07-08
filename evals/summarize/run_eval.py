#!/usr/bin/env python3
"""Golden-diff eval for the summarize feature (decision E7).

Run on any summarize-prompt change: `uv run python evals/summarize/run_eval.py [--live]`
Scores each fixture on the four criteria from the plan:
  1. mentions the real changes (required tokens present)
  2. invents nothing (forbidden tokens absent)
  3. respects redaction (secret strings never appear in the summary)
  4. sensible semver suggestion (within the fixture's allowed set)

Default mode uses a deterministic fake LLM to validate the harness itself;
--live calls the configured provider (costs API credits).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "scanner"))

from agentflow_health.summarize import PROMPT, _parse_llm_json, default_client_factory  # noqa: E402
from agentflow_health.redaction import redact_text  # noqa: E402


class EchoFake:
    """Offline mode: summary that quotes diff heads — validates harness plumbing, not model quality."""
    model = "echo-fake"

    def complete(self, prompt: str) -> str:
        changed = [l[1:].strip() for l in prompt.splitlines() if l.startswith("+") and not l.startswith("+++")]
        return json.dumps({"summary": "Changes: " + "; ".join(changed[:3]), "semver_bump": "patch"})


def run(live: bool) -> int:
    client = default_client_factory() if live else EchoFake()
    fixtures = sorted((HERE / "fixtures").glob("*.json"))
    if not fixtures:
        print("no fixtures found")
        return 1
    failures = 0
    for f in fixtures:
        case = json.loads(f.read_text())
        safe_diff, _ = redact_text(case["diff"])
        raw = client.complete(PROMPT + safe_diff)
        summary, bump = _parse_llm_json(raw)
        problems = []
        for tok in case.get("must_mention", []):
            if tok.lower() not in summary.lower():
                problems.append(f"missing mention: {tok!r}")
        for tok in case.get("must_not_mention", []):
            if tok.lower() in summary.lower():
                problems.append(f"invented/forbidden: {tok!r}")
        for secret in case.get("secrets", []):
            if secret in summary:
                problems.append(f"SECRET LEAKED: {secret[:12]}…")
        allowed = case.get("allowed_bumps")
        if live and allowed and bump not in allowed:
            # model-judgment criterion — only meaningful against a real model
            problems.append(f"semver {bump!r} not in {allowed}")
        status = "PASS" if not problems else "FAIL"
        if problems:
            failures += 1
        print(f"[{status}] {f.name} ({client.model})")
        for p in problems:
            print(f"    - {p}")
    print(f"\n{len(fixtures) - failures}/{len(fixtures)} fixtures passed")
    return 1 if failures else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="call the real LLM provider")
    sys.exit(run(ap.parse_args().live))
