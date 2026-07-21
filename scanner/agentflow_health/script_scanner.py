"""Resolve profile scripts and extract absolute path references (for the proposer)."""
from __future__ import annotations

import re
from pathlib import Path

from .skill_scanner import file_hash

# Absolute paths and $HOME-ish paths appearing in script/prompt text.
_PATH_RE = re.compile(r"(?:/Users/[^\s'\"`,)\]}]+|~/[^\s'\"`,)\]}]+)")
# Python-style home-anchored constructions: HOME / "Documents/..." or Path.home() / '...'
_HOME_CONSTRUCT_RE = re.compile(r"(?:Path\.home\(\)|\bHOME\b)\s*/\s*[\"']([^\"']{4,})[\"']")
# Generic paths that appear everywhere and carry no lineage signal.
_GENERIC_PARTS = ("/bin/", "/usr/", "/opt/", "site-packages", "/tmp/", "node_modules", "/.local/", "/.env")


def _contained_relative_path(root: Path, value: str | None) -> Path | None:
    if not isinstance(value, str) or not value or any(ch.isspace() for ch in value):
        return None
    if value.startswith("~") or "\\" in value or "?" in value or "#" in value or "://" in value:
        return None
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    resolved_root = root.resolve()
    candidate = (resolved_root / relative).resolve(strict=False)
    if not candidate.is_relative_to(resolved_root):
        return None
    return candidate


def resolve_script_ref(scripts_dir: Path, script_name: str | None) -> dict | None:
    path = _contained_relative_path(scripts_dir, script_name)
    if path is None:
        return None
    return {
        "kind": "script",
        "path": str(path),
        "exists": path.exists(),
        "hash": file_hash(path) if path.exists() else None,
        "version_label": None,
    }


def extract_paths(text: str | None) -> set[str]:
    if not text:
        return set()
    out: set[str] = set()
    for m in _PATH_RE.finditer(text):
        p = m.group(0).rstrip(".:;")
        if any(g in p for g in _GENERIC_PARTS):
            continue
        out.add(p)
    home = str(Path.home())
    for m in _HOME_CONSTRUCT_RE.finditer(text):
        rel = m.group(1).strip("/")
        p = f"{home}/{rel}"
        if any(g in p for g in _GENERIC_PARTS):
            continue
        out.add(p)
    return out


def script_referenced_paths(script_path: Path) -> set[str]:
    if not script_path.exists():
        return set()
    try:
        return extract_paths(script_path.read_text(errors="replace"))
    except OSError:
        return set()
