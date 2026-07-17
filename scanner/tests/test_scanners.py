"""Battery: cron/skill/script scanners + redaction (single module)."""
import json

from agentflow_health.cron_scanner import job_to_process, load_jobs
from agentflow_health.redaction import REDACTED, Redactor, is_sensitive_path, redact_text
from agentflow_health.script_scanner import extract_paths
from agentflow_health.skill_scanner import resolve_skill_ref


def test_load_jobs_parses_fixture(fixture_profile):
    jobs, findings = load_jobs(fixture_profile / "cron" / "jobs.json")
    assert len(jobs) == 4
    assert findings == []
    ids = {j["id"] for j in jobs}
    assert {"scout001", "analysis001", "gate001", "agentic01"} == ids


def test_load_jobs_missing_file_is_partial_finding(tmp_path):
    jobs, findings = load_jobs(tmp_path / "nope" / "jobs.json")
    assert jobs == []
    assert findings[0]["type"] == "missing_source"
    assert findings[0]["severity"] == "critical"


def test_load_jobs_malformed_json_no_crash(tmp_path):
    bad = tmp_path / "jobs.json"
    bad.write_text("{not json")
    jobs, findings = load_jobs(bad)
    assert jobs == []
    assert findings[0]["type"] == "parse_error"


def test_job_to_process_maps_status_runtime_and_enabled_without_hiding_history(fixture_profile):
    jobs, _ = load_jobs(fixture_profile / "cron" / "jobs.json")
    analysis = next(j for j in jobs if j["id"] == "analysis001")
    analysis = {**analysis, "enabled": False}
    proc = job_to_process(analysis)
    assert proc["status"] == "error"  # historical health remains independent of disabled state
    assert proc["enabled"] is False
    assert proc["runtime"]["no_agent"] is True
    assert proc["schedule"] == "0 8 * * 5"
    gate = job_to_process(next(j for j in jobs if j["id"] == "gate001"))
    assert gate["status"] == "never_run"
    assert gate["enabled"] is None


def test_skill_resolve_reads_semver_frontmatter(fixture_profile):
    ref = resolve_skill_ref(fixture_profile / "skills", "job-applier-skill")
    assert ref["exists"] is True
    assert ref["version"] == "1.5.4"
    missing = resolve_skill_ref(fixture_profile / "skills", "no-such-skill")
    assert missing["exists"] is False


def test_extract_paths_skips_generic():
    text = "reads /Users/testuser/vault/watchlist.json and /usr/bin/python3 plus /opt/x"
    paths = extract_paths(text)
    assert "/Users/testuser/vault/watchlist.json" in paths
    assert all("/usr/" not in p and "/opt/" not in p for p in paths)


def test_redactor_catches_token_patterns():
    text, n = redact_text("auth with Bearer abcdef1234567890xyz and sk-proj12345678 done")
    assert n == 2
    assert "Bearer" not in text or "[REDACTED]" in text
    assert "sk-proj" not in text


def test_redactor_high_entropy():
    secret = "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dF3gH5jK7m"
    text, n = redact_text(f"key={secret}")
    assert n >= 1
    assert secret not in text


def test_redactor_leaves_normal_text():
    text, n = redact_text("Weekly AI analysis briefing to Knowledge OS ran fine at 08:00")
    assert n == 0
    assert "Knowledge OS" in text


def test_sensitive_paths():
    assert is_sensitive_path("/Users/x/.env")
    assert is_sensitive_path("/Users/x/google_token.json")
    assert is_sensitive_path("/Users/x/auth.json")
    assert not is_sensitive_path("/Users/x/vault/note.md")


def test_redactor_counts_only_no_values():
    r = Redactor()
    out = r.text("Bearer abcdef1234567890xyz")
    assert r.applied == 1
    assert "abcdef1234567890xyz" not in out
    assert REDACTED not in out  # REDACTED label is for UI fields, not inline text


def test_extract_paths_home_constructions():
    from pathlib import Path
    text = 'VAULT_DIR = HOME / "Documents/Obsidian Vault/Investment analysis"\nX = Path.home() / \'.hermes/scripts/watchlist.json\''
    paths = extract_paths(text)
    home = str(Path.home())
    assert f"{home}/Documents/Obsidian Vault/Investment analysis" in paths
    assert f"{home}/.hermes/scripts/watchlist.json" in paths
