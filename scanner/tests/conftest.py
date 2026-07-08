from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_profile() -> Path:
    return FIXTURES / "profile"


@pytest.fixture
def fixture_sessions() -> Path:
    return FIXTURES / "sessions"


@pytest.fixture
def cache(tmp_path):
    from agentflow_health.evidence.cache import EvidenceCache
    return EvidenceCache(tmp_path / "cache")
