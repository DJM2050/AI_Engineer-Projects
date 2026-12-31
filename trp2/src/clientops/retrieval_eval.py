"""Offline retrieval evaluation metrics for frozen, synthetic or authorized query sets."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from clientops.identity import AuthenticatedPrincipal
from clientops.orchestration import EvidenceItem


@dataclass(frozen=True)
class RetrievalCase:
    query: str
    relevant_evidence_ids: frozenset[str]


@dataclass(frozen=True)
class RetrievalMetrics:
    query_count: int
    precision_at_k: float
    recall_at_k: float
    mean_reciprocal_rank: float
    k: int


class Retriever(Protocol):
    def retrieve(self, principal: AuthenticatedPrincipal, query: str) -> list[EvidenceItem]: ...


def evaluate_retrieval(
    retriever: Retriever,
    principal: AuthenticatedPrincipal,
    cases: tuple[RetrievalCase, ...],
    *,
    k: int = 5,
) -> RetrievalMetrics:
    if not cases or k < 1:
        raise ValueError("evaluation_cases_and_positive_k_required")
    precision_total = 0.0
    recall_total = 0.0
    reciprocal_rank_total = 0.0
    for case in cases:
        if not case.query.strip() or not case.relevant_evidence_ids:
            raise ValueError("each_case_requires_query_and_relevant_evidence")
        results = retriever.retrieve(principal, case.query)[:k]
        returned_ids = [item.evidence_id for item in results]
        relevant = case.relevant_evidence_ids
        hits = sum(1 for evidence_id in returned_ids if evidence_id in relevant)
        precision_total += hits / k
        recall_total += hits / len(relevant)
        first_relevant_rank = next(
            (rank for rank, evidence_id in enumerate(returned_ids, start=1)
             if evidence_id in relevant),
            None,
        )
        if first_relevant_rank is not None:
            reciprocal_rank_total += 1 / first_relevant_rank
    count = len(cases)
    return RetrievalMetrics(
        query_count=count,
        precision_at_k=precision_total / count,
        recall_at_k=recall_total / count,
        mean_reciprocal_rank=reciprocal_rank_total / count,
        k=k,
    )
