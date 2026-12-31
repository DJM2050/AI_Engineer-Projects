"""Deterministic, offset-preserving document chunking for retrieval baselines."""
from __future__ import annotations

import re
from dataclasses import dataclass

from clientops.retrieval import KnowledgeDocument


_WORD = re.compile(r"\S+")


@dataclass(frozen=True)
class SourceDocument:
    document_id: str
    tenant_id: str
    version: int
    content: str
    source_ref: str
    source_confidence: float = 0.95
    allowed_subjects: frozenset[str] = frozenset()


def chunk_source_document(
    source: SourceDocument,
    *,
    max_words: int = 400,
    overlap_words: int = 50,
) -> tuple[KnowledgeDocument, ...]:
    """Create stable overlapping chunks while preserving source offsets in citations."""
    if max_words < 1 or not 0 <= overlap_words < max_words:
        raise ValueError("invalid_chunk_configuration")
    if not source.document_id.strip() or not source.tenant_id.strip() or not source.source_ref.strip():
        raise ValueError("source_document_fields_required")
    if source.version < 1 or not 0 <= source.source_confidence <= 1:
        raise ValueError("invalid_source_version_or_confidence")
    matches = list(_WORD.finditer(source.content))
    if not matches:
        return ()
    chunks: list[KnowledgeDocument] = []
    start = 0
    index = 0
    while start < len(matches):
        end = min(start + max_words, len(matches))
        char_start = matches[start].start()
        char_end = matches[end - 1].end()
        chunk_id = f"{source.document_id}#chunk-{index:04d}"
        chunks.append(KnowledgeDocument(
            document_id=chunk_id,
            tenant_id=source.tenant_id,
            version=source.version,
            content=source.content[char_start:char_end],
            source_ref=(
                f"{source.source_ref}#chunk={index}&start={char_start}&end={char_end}"
            ),
            source_confidence=source.source_confidence,
            allowed_subjects=source.allowed_subjects,
        ))
        if end == len(matches):
            break
        start = end - overlap_words
        index += 1
    return tuple(chunks)
