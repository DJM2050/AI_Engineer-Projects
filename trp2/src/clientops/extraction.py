"""Deterministic extraction baseline; model adapters can implement the same contract."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ExtractionResult:
    fields: dict[str, str]
    confidence: float
    needs_review: bool
    missing_fields: tuple[str, ...]


_PATTERNS = {
    "customer_ref": re.compile(r"(?im)^\s*customer\s*ref\s*:\s*(.+?)\s*$"),
    "request_type": re.compile(r"(?im)^\s*request\s*type\s*:\s*(.+?)\s*$"),
    "contact_email": re.compile(r"(?im)^\s*email\s*:\s*([\w.+-]+@[\w.-]+\.[A-Za-z]{2,})\s*$"),
}


def extract_text_fields(text: str, review_threshold: float = 0.8) -> ExtractionResult:
    """Extract a deliberately narrow synthetic form; do not treat as OCR or production NLP."""
    fields: dict[str, str] = {}
    for name, pattern in _PATTERNS.items():
        match = pattern.search(text)
        if match:
            fields[name] = match.group(1).strip()

    required = ("customer_ref", "request_type")
    missing = tuple(field for field in required if field not in fields)
    confidence = len(required) - len(missing)
    confidence = confidence / len(required)
    return ExtractionResult(
        fields=fields,
        confidence=confidence,
        needs_review=confidence < review_threshold,
        missing_fields=missing,
    )
