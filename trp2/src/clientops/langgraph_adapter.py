"""Optional LangGraph adapter over the existing policy-enforced workflow ports."""
from __future__ import annotations

from typing import Any, TypedDict

from clientops.agent_runtime import ActionPlan, ActionRuntime
from clientops.identity import AuthenticatedPrincipal
from clientops.orchestration import (
    EvidenceItem,
    EvidenceRetriever,
    Recommendation,
    RecommendationEngine,
    WorkflowStage,
)
from clientops.policy import ExecutionBudget


class AgentGraphState(TypedDict, total=False):
    principal: AuthenticatedPrincipal
    case_id: str
    request: str
    retriever: EvidenceRetriever
    recommender: RecommendationEngine
    budget: ExecutionBudget
    estimated_tokens: int
    evidence: tuple[EvidenceItem, ...]
    recommendation: Recommendation
    action_plan: ActionPlan
    stage: str
    reason: str


def build_langgraph_workflow(action_runtime: ActionRuntime):
    """Build an optional graph; all writes still pass through ActionRuntime policy."""
    try:
        from langgraph.graph import END, START, StateGraph
    except ImportError as exc:
        raise RuntimeError(
            "install clientops-intelligence[agent] to use the LangGraph adapter"
        ) from exc

    def retrieve_node(state: AgentGraphState) -> dict[str, Any]:
        principal = state["principal"]
        evidence = tuple(state["retriever"].retrieve(principal, state["request"]))
        if any(item.tenant_id != principal.tenant_id for item in evidence):
            raise PermissionError("cross_tenant_evidence_rejected")
        if any(not 0 <= item.confidence <= 1 for item in evidence):
            raise ValueError("invalid_evidence_confidence")
        if not evidence:
            return {
                "evidence": evidence,
                "stage": WorkflowStage.NEEDS_REVIEW.value,
                "reason": "no_retrievable_evidence",
            }
        if any(item.confidence < 0.7 for item in evidence):
            return {
                "evidence": evidence,
                "stage": WorkflowStage.NEEDS_REVIEW.value,
                "reason": "evidence_below_confidence_threshold",
            }
        return {"evidence": evidence, "stage": "evidence_validated"}

    def route_after_retrieval(state: AgentGraphState) -> str:
        return "review" if state.get("stage") == WorkflowStage.NEEDS_REVIEW.value else "recommend"

    def recommend_node(state: AgentGraphState) -> dict[str, Any]:
        recommendation = state["recommender"].recommend(
            state["request"], state["evidence"]
        )
        available = {item.evidence_id for item in state["evidence"]}
        if (
            not recommendation.evidence_ids
            or not set(recommendation.evidence_ids).issubset(available)
        ):
            return {
                "recommendation": recommendation,
                "stage": WorkflowStage.NEEDS_REVIEW.value,
                "reason": "recommendation_not_grounded_in_retrieved_evidence",
            }
        if not 0 <= recommendation.confidence <= 1:
            raise ValueError("invalid_recommendation_confidence")
        if recommendation.confidence < 0.7:
            return {
                "recommendation": recommendation,
                "stage": WorkflowStage.NEEDS_REVIEW.value,
                "reason": "recommendation_below_confidence_threshold",
            }
        if recommendation.action_tool is None:
            if recommendation.action_payload is not None:
                return {
                    "recommendation": recommendation,
                    "stage": WorkflowStage.NEEDS_REVIEW.value,
                    "reason": "action_payload_without_action_tool",
                }
            return {
                "recommendation": recommendation,
                "stage": WorkflowStage.RECOMMENDATION_READY.value,
            }
        if recommendation.action_payload is None:
            return {
                "recommendation": recommendation,
                "stage": WorkflowStage.NEEDS_REVIEW.value,
                "reason": "action_tool_without_payload",
            }
        return {
            "recommendation": recommendation,
            "stage": "action_ready",
        }

    def route_after_recommendation(state: AgentGraphState) -> str:
        if state.get("stage") == WorkflowStage.NEEDS_REVIEW.value:
            return "review"
        if state.get("stage") == WorkflowStage.RECOMMENDATION_READY.value:
            return "finish"
        return "prepare_action"

    def prepare_action_node(state: AgentGraphState) -> dict[str, Any]:
        recommendation = state["recommendation"]
        try:
            plan = action_runtime.prepare(
                state["principal"],
                tool_name=recommendation.action_tool,
                payload=recommendation.action_payload,
                idempotency_key=f"{state['case_id']}:{recommendation.action_tool}",
                budget=state["budget"],
                estimated_tokens=state["estimated_tokens"],
            )
        except PermissionError as exc:
            return {
                "stage": WorkflowStage.DENIED.value,
                "reason": str(exc),
            }
        return {
            "action_plan": plan,
            "stage": WorkflowStage.AWAITING_APPROVAL.value,
        }

    graph = StateGraph(AgentGraphState)
    graph.add_node("retrieve", retrieve_node)
    graph.add_node("recommend", recommend_node)
    graph.add_node("prepare_action", prepare_action_node)
    graph.add_node("review", lambda state: state)
    graph.add_node("finish", lambda state: state)
    graph.add_edge(START, "retrieve")
    graph.add_conditional_edges(
        "retrieve",
        route_after_retrieval,
        {"review": "review", "recommend": "recommend"},
    )
    graph.add_conditional_edges(
        "recommend",
        route_after_recommendation,
        {
            "review": "review",
            "finish": "finish",
            "prepare_action": "prepare_action",
        },
    )
    graph.add_edge("prepare_action", END)
    graph.add_edge("review", END)
    graph.add_edge("finish", END)
    return graph.compile()
