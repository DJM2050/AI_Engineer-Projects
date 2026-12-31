"""Framework-neutral evidence-first orchestration contract.

The orchestrator coordinates injected retrieval/recommendation ports. It does not
call an LLM, execute external writes, or treat model output as authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from .agent_runtime import ActionPlan, ActionRuntime
from .identity import AuthenticatedPrincipal
from .policy import ExecutionBudget


class WorkflowStage(StrEnum):
    RECEIVED = "received"
    NEEDS_REVIEW = "needs_review"
    RECOMMENDATION_READY = "recommendation_ready"
    AWAITING_APPROVAL = "awaiting_approval"
    DENIED = "denied"


@dataclass(frozen=True)
class EvidenceItem:
    evidence_id: str
    tenant_id: str
    text: str
    confidence: float
    source_ref: str
    relevance_score: float = 0.0


@dataclass(frozen=True)
class Recommendation:
    summary: str
    confidence: float
    evidence_ids: tuple[str, ...]
    action_tool: str | None = None
    action_payload: dict[str, Any] | None = None


@dataclass(frozen=True)
class WorkflowState:
    case_id: str
    tenant_id: str
    request: str
    stage: WorkflowStage
    evidence: tuple[EvidenceItem, ...] = ()
    recommendation: Recommendation | None = None
    action_plan: ActionPlan | None = None
    reason: str | None = None


class EvidenceRetriever(Protocol):
    def retrieve(
        self, principal: AuthenticatedPrincipal, query: str
    ) -> list[EvidenceItem]: ...


class RecommendationEngine(Protocol):
    def recommend(
        self, request: str, evidence: tuple[EvidenceItem, ...]
    ) -> Recommendation: ...


class EvidenceFirstOrchestrator:
    """Validate tenant evidence, verify grounding, then prepare gated actions."""

    def __init__(
        self,
        *,
        action_runtime: ActionRuntime,
        minimum_evidence_confidence: float = 0.7,
        minimum_recommendation_confidence: float = 0.7,
    ) -> None:
        if not 0 <= minimum_evidence_confidence <= 1:
            raise ValueError("invalid_evidence_confidence_threshold")
        if not 0 <= minimum_recommendation_confidence <= 1:
            raise ValueError("invalid_recommendation_confidence_threshold")
        self._actions = action_runtime
        self._minimum_evidence_confidence = minimum_evidence_confidence
        self._minimum_recommendation_confidence = minimum_recommendation_confidence

    def run(
        self,
        principal: AuthenticatedPrincipal,
        *,
        case_id: str,
        request: str,
        retriever: EvidenceRetriever,
        recommender: RecommendationEngine,
        budget: ExecutionBudget,
        estimated_tokens: int,
    ) -> WorkflowState:
        if not case_id.strip() or not request.strip():
            raise ValueError("case_id_and_request_required")
        state = WorkflowState(
            case_id=case_id,
            tenant_id=principal.tenant_id,
            request=request,
            stage=WorkflowStage.RECEIVED,
        )
        evidence = tuple(retriever.retrieve(principal, request))
        if any(item.tenant_id != principal.tenant_id for item in evidence):
            raise PermissionError("cross_tenant_evidence_rejected")
        if any(not 0 <= item.confidence <= 1 for item in evidence):
            raise ValueError("invalid_evidence_confidence")
        if not evidence:
            return WorkflowState(**{
                **state.__dict__, "stage": WorkflowStage.NEEDS_REVIEW,
                "reason": "no_retrievable_evidence",
            })
        if any(item.confidence < self._minimum_evidence_confidence for item in evidence):
            return WorkflowState(**{
                **state.__dict__, "stage": WorkflowStage.NEEDS_REVIEW,
                "evidence": evidence, "reason": "evidence_below_confidence_threshold",
            })

        recommendation = recommender.recommend(request, evidence)
        available_ids = {item.evidence_id for item in evidence}
        if not recommendation.evidence_ids or not set(recommendation.evidence_ids).issubset(available_ids):
            return WorkflowState(**{
                **state.__dict__, "stage": WorkflowStage.NEEDS_REVIEW,
                "evidence": evidence, "recommendation": recommendation,
                "reason": "recommendation_not_grounded_in_retrieved_evidence",
            })
        if not 0 <= recommendation.confidence <= 1:
            raise ValueError("invalid_recommendation_confidence")
        if recommendation.confidence < self._minimum_recommendation_confidence:
            return WorkflowState(**{
                **state.__dict__, "stage": WorkflowStage.NEEDS_REVIEW,
                "evidence": evidence, "recommendation": recommendation,
                "reason": "recommendation_below_confidence_threshold",
            })

        if recommendation.action_tool is None:
            if recommendation.action_payload is not None:
                return WorkflowState(**{
                    **state.__dict__, "stage": WorkflowStage.NEEDS_REVIEW,
                    "evidence": evidence, "recommendation": recommendation,
                    "reason": "action_payload_without_action_tool",
                })
            return WorkflowState(**{
                **state.__dict__, "stage": WorkflowStage.RECOMMENDATION_READY,
                "evidence": evidence, "recommendation": recommendation,
            })

        if recommendation.action_payload is None:
            return WorkflowState(**{
                **state.__dict__, "stage": WorkflowStage.NEEDS_REVIEW,
                "evidence": evidence, "recommendation": recommendation,
                "reason": "action_tool_without_payload",
            })
        try:
            plan = self._actions.prepare(
                principal,
                tool_name=recommendation.action_tool,
                payload=recommendation.action_payload,
                idempotency_key=f"{case_id}:{recommendation.action_tool}",
                budget=budget,
                estimated_tokens=estimated_tokens,
            )
        except PermissionError as exc:
            return WorkflowState(**{
                **state.__dict__, "stage": WorkflowStage.DENIED,
                "evidence": evidence, "recommendation": recommendation,
                "reason": str(exc),
            })
        return WorkflowState(**{
            **state.__dict__, "stage": WorkflowStage.AWAITING_APPROVAL,
            "evidence": evidence, "recommendation": recommendation,
            "action_plan": plan,
        })
