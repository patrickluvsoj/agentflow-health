"""Single redaction module (decision E3/5A-quality rule).

Consumed by three call sites — trace derivation (scan), diff summarization
(summarize, BEFORE any LLM call), and static export (report). Never duplicate
this logic elsewhere.
"""
from __future__ import annotations

import math
import re
from collections import Counter

REDACTED = "redacted — open locally"

FIELD_DENYLIST = {
    "token", "secret", "password", "api_key", "apikey", "cookie",
    "authorization", "client_secret", "access_token", "refresh_token",
}

PATH_DENYLIST_PARTS = (
    ".env", "cookie", "token", "auth.json", ".xurl", "oauth",
    "credential", "client_secret", "lastpass",
)

CONTENT_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgho_[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[a-z]-[A-Za-z0-9\-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}"),  # JWT-ish
    re.compile(r"(?i)(client_secret|api[_-]?key|access[_-]?token|refresh[_-]?token|password)\s*[=:]\s*\S{6,}"),
]


def _entropy(s: str) -> float:
    counts = Counter(s)
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in counts.values())


_HIGH_ENTROPY_TOKEN = re.compile(r"\b[A-Za-z0-9+/_\-]{28,}\b")


def _looks_secret(token: str) -> bool:
    if len(set(token)) < 10:
        return False
    classes = sum([
        bool(re.search(r"[a-z]", token)),
        bool(re.search(r"[A-Z]", token)),
        bool(re.search(r"[0-9]", token)),
    ])
    return classes >= 3 and _entropy(token) > 4.2


def is_sensitive_path(path: str) -> bool:
    low = path.lower()
    return any(part in low for part in PATH_DENYLIST_PARTS)


def is_sensitive_field(name: str) -> bool:
    low = name.lower()
    return any(f in low for f in FIELD_DENYLIST)


def redact_text(text: str) -> tuple[str, int]:
    """Redact secret-like content in free text. Returns (text, redaction_count)."""
    if not text:
        return text, 0
    count = 0
    for pat in CONTENT_PATTERNS:
        text, n = pat.subn("[REDACTED]", text)
        count += n

    def _sub_entropy(m: re.Match) -> str:
        nonlocal count
        tok = m.group(0)
        if _looks_secret(tok):
            count += 1
            return "[REDACTED]"
        return tok

    text = _HIGH_ENTROPY_TOKEN.sub(_sub_entropy, text)
    return text, count


class Redactor:
    """Stateful wrapper so callers can report total redactions applied (count only — never values)."""

    def __init__(self) -> None:
        self.applied = 0

    def text(self, value: str | None) -> str | None:
        if value is None:
            return None
        out, n = redact_text(value)
        self.applied += n
        return out

    def path_is_sensitive(self, path: str) -> bool:
        return is_sensitive_path(path)

    def field_is_sensitive(self, name: str) -> bool:
        return is_sensitive_field(name)
