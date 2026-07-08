"""On-demand AI change summaries (decisions D13 + E3).

Pipeline: stored diff -> RedactionPolicy (mandatory, tested) -> LLM ->
VersionRecord (model id + timestamp recorded). The Python CLI is the only
writer; the dashboard merely spawns `agentflow-health summarize ...`.
Raw (unredacted) diffs never leave the machine.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Callable, Protocol

from .redaction import Redactor
from .version_store import VersionStore

PROMPT = """You are summarizing a change to an AI agent workflow definition (a skill prompt, script, or cron config).
Given the unified diff below, reply with STRICT JSON: {"summary": "<2-3 sentence human explanation of the key changes>", "semver_bump": "major|minor|patch"}.
Mention only changes present in the diff. Do not invent changes.

DIFF:
"""


class LLMClient(Protocol):
    model: str

    def complete(self, prompt: str) -> str: ...


class AnthropicClient:
    def __init__(self, api_key: str, model: str = "claude-haiku-4-5-20251001") -> None:
        self.api_key = api_key
        self.model = model

    def complete(self, prompt: str) -> str:
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=json.dumps({
                "model": self.model,
                "max_tokens": 500,
                "messages": [{"role": "user", "content": prompt}],
            }).encode(),
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
        return data["content"][0]["text"]


class OpenAIClient:
    def __init__(self, api_key: str, model: str = "gpt-4o-mini") -> None:
        self.api_key = api_key
        self.model = model

    def complete(self, prompt: str) -> str:
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps({
                "model": self.model,
                "max_tokens": 500,
                "messages": [{"role": "user", "content": prompt}],
            }).encode(),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "content-type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
        return data["choices"][0]["message"]["content"]


def default_client_factory() -> LLMClient:
    import os
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return AnthropicClient(key)
    gstack_key = Path.home() / ".gstack" / "openai.json"
    if gstack_key.exists():
        try:
            data = json.loads(gstack_key.read_text())
            k = data.get("api_key") or data.get("apiKey") or data.get("key")
            if k:
                return OpenAIClient(k)
        except (OSError, json.JSONDecodeError):
            pass
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return OpenAIClient(key)
    raise RuntimeError(
        "No LLM credentials found (ANTHROPIC_API_KEY, OPENAI_API_KEY, or ~/.gstack/openai.json). "
        "The stored diff is still available in the dashboard."
    )


def _parse_llm_json(text: str) -> tuple[str, str | None]:
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start:end + 1])
            bump = obj.get("semver_bump")
            return str(obj.get("summary", text))[:1000], bump if bump in ("major", "minor", "patch") else None
        except json.JSONDecodeError:
            pass
    return text.strip()[:1000], None


def summarize_version(versions_dir: Path, process_id: str, version: str,
                      client_factory: Callable[[], LLMClient] = default_client_factory) -> dict:
    """Summarize one VersionRecord's diff. Returns {ok, summary?, error?}."""
    store = VersionStore(versions_dir)
    records = store.load(process_id)["records"]
    record = next((r for r in records if r["version"] == version), None)
    if record is None:
        return {"ok": False, "error": f"no version {version} for process {process_id}"}
    diff = record.get("diff")
    if not diff:
        return {"ok": False, "error": f"{version} has no stored diff (first version or unchanged files)"}

    # MANDATORY: redact before anything leaves the machine (E3).
    redactor = Redactor()
    safe_diff = redactor.text(diff)

    try:
        client = client_factory()
    except RuntimeError as e:
        return {"ok": False, "error": str(e)}
    try:
        raw = client.complete(PROMPT + safe_diff)
    except Exception as e:  # network/API failures degrade to a clear error, diff stays usable
        return {"ok": False, "error": f"summary failed: {e.__class__.__name__}: {e}"}

    summary, bump = _parse_llm_json(raw)
    store.attach_summary(process_id, version, summary, bump, client.model)
    return {"ok": True, "summary": summary, "semver_bump": bump, "model": client.model,
            "redactions_applied": redactor.applied}
