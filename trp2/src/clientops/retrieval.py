"""Tenant- and ACL-scoped lexical retrieval baseline with BM25 ranking."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import math
import re

from clientops.identity import AuthenticatedPrincipal
from clientops.orchestration import EvidenceItem


_TOKEN = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True)
class KnowledgeDocument:
    document_id: str
    tenant_id: str
    version: int
    content: str
    source_ref: str
    source_confidence: float = 0.95
    allowed_subjects: frozenset[str] = frozenset()


class BM25Retriever:
    """Small deterministic BM25 index; filters tenant and subject ACL before ranking.

    This is a lexical baseline for tests and local demos, not a semantic vector index.
    """

    def __init__(
        self,
        documents: tuple[KnowledgeDocument, ...],
        *,
        top_k: int = 5,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        if top_k < 1 or k1 <= 0 or not 0 <= b <= 1:
            raise ValueError("invalid_bm25_configuration")
        identities = [(doc.tenant_id, doc.document_id, doc.version) for doc in documents]
        if len(identities) != len(set(identities)):
            raise ValueError("duplicate_document_version")
        for doc in documents:
            if not doc.document_id.strip() or not doc.tenant_id.strip() or not doc.content.strip():
                raise ValueError("knowledge_document_fields_required")
            if doc.version < 1 or not 0 <= doc.source_confidence <= 1:
                raise ValueError("invalid_document_version_or_confidence")
        self._documents = documents
        self._top_k = top_k
        self._k1 = k1
        self._b = b

    @staticmethod
    def _tokens(text: str) -> list[str]:
        return [token.casefold() for token in _TOKEN.findall(text)]

    def retrieve(self, principal: AuthenticatedPrincipal, query: str) -> list[EvidenceItem]:
        query_tokens = self._tokens(query)
        if not query_tokens:
            return []
        allowed = [
            doc for doc in self._documents
            if doc.tenant_id == principal.tenant_id
            and (not doc.allowed_subjects or principal.subject in doc.allowed_subjects)
        ]
        if not allowed:
            return []
        tokenized = [self._tokens(doc.content) for doc in allowed]
        lengths = [len(tokens) for tokens in tokenized]
        average_length = sum(lengths) / len(lengths) if lengths else 0
        document_frequency: Counter[str] = Counter()
        for tokens in tokenized:
            document_frequency.update(set(tokens))
        total_docs = len(allowed)
        scored: list[tuple[float, KnowledgeDocument]] = []
        for doc, tokens, length in zip(allowed, tokenized, lengths, strict=True):
            frequencies = Counter(tokens)
            score = 0.0
            for term in query_tokens:
                frequency = frequencies[term]
                if not frequency:
                    continue
                df = document_frequency[term]
                inverse_frequency = math.log(
                    1 + (total_docs - df + 0.5) / (df + 0.5)
                )
                denominator = frequency + self._k1 * (
                    1 - self._b + self._b * length / max(average_length, 1)
                )
                score += inverse_frequency * (
                    frequency * (self._k1 + 1) / denominator
                )
            if score > 0:
                scored.append((score, doc))
        scored.sort(key=lambda item: (-item[0], item[1].document_id, item[1].version))
        return [
            EvidenceItem(
                evidence_id=f"{doc.document_id}:v{doc.version}",
                tenant_id=doc.tenant_id,
                text=doc.content,
                confidence=doc.source_confidence,
                source_ref=doc.source_ref,
                relevance_score=score,
            )
            for score, doc in scored[: self._top_k]
        ]
