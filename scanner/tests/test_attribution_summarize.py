"""Battery: attribution (D15/D16) + summarize (E3 redact-before-LLM, mandatory)."""
import json

from agentflow_health.attribution import attribute_chat_sessions
from agentflow_health.summarize import summarize_version
from agentflow_health.version_store import VersionStore


def _definitions(detached=None):
    return [{
        "workflow_id": "wf-applier",
        "status": "confirmed",
        "primary_skill": "job-applier-skill",
        "detached_sessions": detached or [],
        "process_ids": [],
    }]


def test_attribution_matches_primary_skill_only(fixture_sessions, cache):
    by_wf, report = attribute_chat_sessions(fixture_sessions, _definitions(), cache)
    # chat1 mentions job-applier-skill -> attributed; chat2 mentions google-workspace/obsidian only -> NOT
    assert len(by_wf["wf-applier"]) == 1
    assert report["total_chat_sessions"] == 2
    assert report["attributed"] == 1
    assert report["unattributed"] == 1


def test_attribution_detached_sessions_survive(fixture_sessions, cache):
    detached = ["session_20260702_150000_ab12cd.json"]
    by_wf, report = attribute_chat_sessions(fixture_sessions, _definitions(detached), cache)
    assert "wf-applier" not in by_wf
    assert report["attributed"] == 0


def test_attribution_skips_unconfirmed_definitions(fixture_sessions, cache):
    defs = _definitions()
    defs[0]["status"] = "proposed"
    by_wf, _ = attribute_chat_sessions(fixture_sessions, defs, cache)
    assert by_wf == {}


class FakeLLM:
    """Captures the prompt so tests can prove redaction happened BEFORE the LLM boundary."""
    model = "fake-model"
    last_prompt: str | None = None

    def complete(self, prompt: str) -> str:
        FakeLLM.last_prompt = prompt
        return json.dumps({"summary": "Changed the step wording.", "semver_bump": "patch"})


def _store_with_diff(tmp_path, diff_text):
    store = VersionStore(tmp_path / "versions")
    data = {"process_id": "p1", "records": [
        {"version": "v1", "hash": "a", "detected_at": "t", "semver_label": None, "diff": None,
         "diff_stat": None, "ai_summary": None, "ai_semver_suggestion": None, "ai_model": None, "ai_generated_at": None},
        {"version": "v2", "hash": "b", "detected_at": "t", "semver_label": None, "diff": diff_text,
         "diff_stat": "+1/-0", "ai_summary": None, "ai_semver_suggestion": None, "ai_model": None, "ai_generated_at": None},
    ], "file_snapshots": {}}
    store.save(data)
    return store


def test_summarize_redacts_before_llm(tmp_path):
    """MANDATORY failing-build test (E6): secret-laden diff must arrive at the LLM redacted."""
    secret = "Bearer abcdef1234567890xyz"
    _store_with_diff(tmp_path, f"+ use {secret} for auth")
    FakeLLM.last_prompt = None
    result = summarize_version(tmp_path / "versions", "p1", "v2", client_factory=FakeLLM)
    assert result["ok"] is True
    assert FakeLLM.last_prompt is not None
    assert "abcdef1234567890xyz" not in FakeLLM.last_prompt
    assert "[REDACTED]" in FakeLLM.last_prompt


def test_summarize_persists_model_and_timestamp(tmp_path):
    _store_with_diff(tmp_path, "+ minor change")
    summarize_version(tmp_path / "versions", "p1", "v2", client_factory=FakeLLM)
    store = VersionStore(tmp_path / "versions")
    v2 = store.load("p1")["records"][1]
    assert v2["ai_summary"] == "Changed the step wording."
    assert v2["ai_semver_suggestion"] == "patch"
    assert v2["ai_model"] == "fake-model"
    assert v2["ai_generated_at"] is not None


def test_summarize_no_credentials_clear_error(tmp_path):
    _store_with_diff(tmp_path, "+ change")

    def no_creds():
        raise RuntimeError("No LLM credentials found")

    result = summarize_version(tmp_path / "versions", "p1", "v2", client_factory=no_creds)
    assert result["ok"] is False
    assert "credentials" in result["error"]
    # diff remains intact and usable
    assert VersionStore(tmp_path / "versions").load("p1")["records"][1]["diff"] == "+ change"


def test_summarize_no_diff_first_version(tmp_path):
    _store_with_diff(tmp_path, "+ change")
    result = summarize_version(tmp_path / "versions", "p1", "v1", client_factory=FakeLLM)
    assert result["ok"] is False
    assert "no stored diff" in result["error"]


def test_summarize_llm_failure_degrades(tmp_path):
    _store_with_diff(tmp_path, "+ change")

    class Boom:
        model = "boom"

        def complete(self, prompt):
            raise ConnectionError("api down")

    result = summarize_version(tmp_path / "versions", "p1", "v2", client_factory=Boom)
    assert result["ok"] is False
    assert "summary failed" in result["error"]
