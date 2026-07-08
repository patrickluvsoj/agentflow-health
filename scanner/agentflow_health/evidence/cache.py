"""Incremental evidence cache (decision E8).

Run evidence is immutable once a run ends: derived traces are cached keyed by
(path, mtime, size). `--full` bypasses reads (still writes fresh entries).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable


class EvidenceCache:
    def __init__(self, cache_dir: Path, enabled: bool = True) -> None:
        self.cache_dir = cache_dir
        self.enabled = enabled
        self.reused = 0
        self.derived = 0

    def _key(self, path: Path) -> tuple[str, Path] | None:
        try:
            stat = path.stat()
        except OSError:
            return None
        raw = f"{path}|{stat.st_mtime_ns}|{stat.st_size}"
        digest = hashlib.sha256(raw.encode()).hexdigest()[:24]
        return raw, self.cache_dir / f"{digest}.json"

    def get_or_derive(self, path: Path, derive: Callable[[Path], Any]) -> Any:
        keyed = self._key(path)
        if keyed is None:
            self.derived += 1
            return derive(path)
        raw, cache_file = keyed
        if self.enabled and cache_file.exists():
            try:
                entry = json.loads(cache_file.read_text())
                if entry.get("key") == raw:
                    self.reused += 1
                    return entry["value"]
            except (json.JSONDecodeError, KeyError, OSError):
                pass
        value = derive(path)
        self.derived += 1
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"key": raw, "value": value}))
        except OSError:
            pass
        return value
