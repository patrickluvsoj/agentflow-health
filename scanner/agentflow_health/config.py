from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = REPO_ROOT / "schema"

# Session evidence lives outside the profile in stock Hermes installs.
DEFAULT_SESSIONS_DIR = Path.home() / ".hermes" / "sessions"
DEFAULT_PROFILE = Path.home() / ".hermes" / "profiles" / "daily"


@dataclass
class ScanConfig:
    profile: Path = DEFAULT_PROFILE
    sessions_dir: Path = DEFAULT_SESSIONS_DIR
    out_dir: Path = field(default_factory=lambda: Path.cwd() / ".agentflow-health")
    full: bool = False  # bypass the evidence cache (E8)

    @property
    def jobs_file(self) -> Path:
        return self.profile / "cron" / "jobs.json"

    @property
    def cron_output_dir(self) -> Path:
        return self.profile / "cron" / "output"

    @property
    def run_records_dir(self) -> Path:
        # E1 drop directory — producers write here, scanner reads only.
        return self.profile / "run-records"

    @property
    def skills_dir(self) -> Path:
        return self.profile / "skills"

    @property
    def scripts_dir(self) -> Path:
        return self.profile / "scripts"

    @property
    def manifests_dir(self) -> Path:
        return self.out_dir / "manifests" / "workflows"

    @property
    def snapshots_dir(self) -> Path:
        return self.out_dir / "snapshots"

    @property
    def versions_dir(self) -> Path:
        return self.out_dir / "versions"

    @property
    def workflows_dir(self) -> Path:
        # WorkflowDefinitions (proposed + confirmed), user-editable.
        return self.out_dir / "workflows"

    @property
    def cache_dir(self) -> Path:
        return self.out_dir / "cache" / "evidence"

    @property
    def reports_dir(self) -> Path:
        return self.out_dir / "reports"


def load_schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / name).read_text())


def profile_theme(profile: Path) -> str | None:
    """Report the profile's dashboard theme name (decision 5A/D15 — scanner-owned)."""
    cfg = profile / "config.yaml"
    if not cfg.exists():
        return None
    for line in cfg.read_text(errors="replace").splitlines():
        stripped = line.strip()
        if stripped.startswith("theme:"):
            return stripped.split(":", 1)[1].strip() or None
    return None
