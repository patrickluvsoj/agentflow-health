"""Resolve profile scripts and extract absolute path references (for the proposer)."""
from __future__ import annotations

import re
from pathlib import Path

from .skill_scanner import file_hash

# Absolute paths and $HOME-ish paths appearing in script/prompt text.
_PATH_RE = re.compile(r"(?:/Users/[^\s'\"`,)\]}]+|~/[^\s'\"`,)\]}]+)")
# Generic paths that appear everywhere and carry no lineage signal.
_GENERIC_PARTS = ("/bin/", "/usr/", "/opt/", "site-packages", "/tmp/", "node_modules")


def resolve_script_ref(scripts_dir: Path, script_name: str | None) -> dict | None:
    if not script_name:
        return None
    path = scripts_dir / script_name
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
    return out


def script_referenced_paths(script_path: Path) -> set[str]:
    if not script_path.exists():
        return set()
    try:
        return extract_paths(script_path.read_text(errors="replace"))
    except OSError:
        return set()
