import os
import subprocess
import sys

from agentflow_health.time_utils import latest_iso_utc, normalize_iso_to_utc


def test_normalize_aware_iso_to_utc():
    value, finding = normalize_iso_to_utc("2026-07-16T12:34:56-07:00", field="started_at", path="run.json")
    assert value == "2026-07-16T19:34:56+00:00"
    assert finding is None


def test_normalize_naive_legacy_timestamp_emits_info_finding():
    value, finding = normalize_iso_to_utc("2026-07-16T12:34:56", field="started_at", path="legacy.md")
    assert value.endswith("+00:00")
    assert finding["type"] == "legacy_naive_timestamp"
    assert finding["severity"] == "info"
    assert finding["path"] == "legacy.md"


def test_invalid_timestamp_is_visible_unknown():
    value, finding = normalize_iso_to_utc("not a timestamp", field="started_at", path="bad.json")
    assert value is None
    assert finding["type"] == "invalid_timestamp"
    assert finding["severity"] == "warning"
    assert finding["message"]


def test_latest_iso_utc_ignores_invalid_and_uses_max_valid_start():
    runs = [
        {"started_at": "2026-07-16T10:00:00Z"},
        {"started_at": "bad"},
        {"started_at": "2026-07-16T09:00:00-07:00"},
    ]
    assert latest_iso_utc(runs) == "2026-07-16T16:00:00+00:00"


def test_timestamp_finding_id_is_stable_across_python_hash_seeds():
    code = (
        "from agentflow_health.time_utils import normalize_iso_to_utc; "
        "print(normalize_iso_to_utc('bad', field='started_at', path='run.json')[1]['finding_id'])"
    )
    values = []
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        values.append(subprocess.check_output([sys.executable, "-c", code], env=env, text=True).strip())
    assert values[0] == values[1]
