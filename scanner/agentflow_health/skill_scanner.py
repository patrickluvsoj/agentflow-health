"""Resolve skill names to SKILL.md paths; read semver frontmatter; hash."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

_VERSION_RE = re.compile(r"^version:\s*([^\s#]+)", re.MULTILINE)
_SKILL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def file_hash(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def find_skill(skills_dir: Path, name: str) -> Path | None:
    """Skills live at <skills_dir>/<category>/<name>/SKILL.md (or <skills_dir>/<name>/SKILL.md)."""
    if not isinstance(name, str) or not _SKILL_NAME_RE.fullmatch(name):
        return None
    root = skills_dir.resolve()
    direct = skills_dir / name / "SKILL.md"
    if direct.exists() and direct.resolve().is_relative_to(root):
        return direct.resolve()
    if not skills_dir.exists():
        return None
    for candidate in skills_dir.glob(f"*/{name}/SKILL.md"):
        resolved = candidate.resolve()
        if resolved.is_relative_to(root):
            return resolved
    return None


def skill_frontmatter_version(path: Path) -> str | None:
    try:
        head = path.read_text(errors="replace")[:2000]
    except OSError:
        return None
    m = _VERSION_RE.search(head)
    return m.group(1) if m else None


def resolve_skill_ref(skills_dir: Path, name: str) -> dict:
    path = find_skill(skills_dir, name)
    return {
        "name": name,
        "path": str(path) if path else None,
        "exists": path is not None,
        "version": skill_frontmatter_version(path) if path else None,
    }
