"""Deterministic baseline redaction for common secrets and email addresses."""
from __future__ import annotations

import re
from dataclasses import dataclass


_PATTERNS = (
    ("private_key", re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----.*?-----END "
        r"(?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
        re.IGNORECASE | re.DOTALL,
    )),
    ("bearer_token", re.compile(
        r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE,
    )),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(
        r"\b(?:ghp|github_pat|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}\b",
    )),
    ("email", re.compile(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    )),
)


@dataclass(frozen=True)
class RedactionResult:
    text: str
    counts: dict[str, int]


class PatternRedactor:
    """Redact common high-confidence patterns; this is not a full DLP system."""

    def redact(self, text: str) -> RedactionResult:
        redacted = text
        counts: dict[str, int] = {}
        for category, pattern in _PATTERNS:
            redacted, count = pattern.subn(f"[REDACTED_{category.upper()}]", redacted)
            if count:
                counts[category] = count
        return RedactionResult(redacted, counts)
