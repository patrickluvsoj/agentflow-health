import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from agentflow_health.artifact_resolver import resolve_data_node
from agentflow_health.config import REPO_ROOT, load_schema
from agentflow_health.report import _artifact_item, _esc, _run_row
import jsonschema


EXAMPLE = REPO_ROOT / "examples" / "workflows" / "linkedin-job-pipeline.sanitized.json"
SENSITIVE_KEYS = {"token", "password", "secret", "authorization", "cookie", "api_key", "access_token", "refresh_token"}


def _walk(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key, child
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def test_sanitized_linkedin_example_is_schema_valid_and_contains_no_personal_values():
    raw = EXAMPLE.read_text()
    data = json.loads(raw)

    jsonschema.Draft202012Validator(load_schema("workflow-definition.schema.json")).validate(data)
    assert "/Users/example/" in raw
    assert f"{Path.home()}/" not in raw
    assert "patrickluvsoj" not in raw.lower()
    assert not re.search(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", raw, re.IGNORECASE)

    for key, value in _walk(data):
        assert key.lower() not in SENSITIVE_KEYS
        if key == "url" and isinstance(value, str):
            parsed = urlsplit(value)
            assert not parsed.username
            assert not parsed.password
            assert not parsed.query
            assert not parsed.fragment


def test_artifact_resolution_never_downgrades_explicit_redaction(tmp_path):
    private_artifact = tmp_path / "ordinary-name.md"
    private_artifact.write_text("private fixture")

    resolved = resolve_data_node({
        "node_id": "private",
        "label": "Private artifact",
        "kind": "document",
        "path": str(private_artifact),
        "state": "unknown",
        "redacted": True,
    })

    assert resolved["state"] == "exists"
    assert resolved["redacted"] is True


def test_static_report_public_boundary_hides_home_private_paths_and_multiline_stdout():
    assert str(Path.home()) not in _esc(Path.home() / "private" / "file.json")
    assert "~/private/file.json" in _esc(Path.home() / "private" / "file.json")

    artifact = _artifact_item({
        "label": "Private application answers",
        "path": str(Path.home() / "Documents" / "answers.md"),
        "state": "exists",
        "redacted": True,
    })
    assert "Private application answers" in artifact
    assert "answers.md" not in artifact
    assert "redacted" in artifact

    row = _run_row({
        "started_at": "2026-07-16T00:00:00+00:00",
        "status": "error",
        "error": {"message": "Script exited with code 2\nstdout:\nprivate application payload"},
        "evidence": {"source": "cron_output", "legacy": True},
    })
    assert "Script exited with code 2" in row
    assert "private application payload" not in row
