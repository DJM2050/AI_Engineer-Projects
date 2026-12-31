import pytest

from clientops.agent_runtime import ActionRuntime
from clientops.identity import AuthenticatedPrincipal
from clientops.langgraph_adapter import build_langgraph_workflow
from clientops.orchestration import EvidenceItem, Recommendation, WorkflowStage
from clientops.policy import ExecutionBudget, ToolDefinition, ToolPolicy

pytest.importorskip("langgraph")


TENANT = "11111111-1111-4111-8111-111111111111"


def principal(subject="requester"):
    return AuthenticatedPrincipal(
        subject, TENANT,
        frozenset({"crm:write", "actions:execute"}),
    )


class Retriever:
    def __init__(self, evidence):
        self.evidence = evidence

    def retrieve(self, principal, query):
        return self.evidence


class Recommender:
    def __init__(self, action=False):
        self.action = action

    def recommend(self, request, evidence):
        return Recommendation(
            "Onboarding evidence is complete.", 0.92, (evidence[0].evidence_id,),
            "crm.account.upsert" if self.action else None,
            {"account_ref": "SYNTH-1"} if self.action else None,
        )


def build():
    policy = ToolPolicy((ToolDefinition("crm.account.upsert", "crm:write", "write"),))
    return build_langgraph_workflow(ActionRuntime(policy))


def initial_state(evidence, action=False):
    return {
        "principal": principal(),
        "case_id": "case-langgraph-1",
        "request": "Assess onboarding readiness",
        "retriever": Retriever(evidence),
        "recommender": Recommender(action),
        "budget": ExecutionBudget(5, 4000),
        "estimated_tokens": 100,
    }


def item(tenant=TENANT, confidence=0.95):
    return EvidenceItem("ev-1", tenant, "Validated onboarding evidence", confidence, "synthetic://ev-1")


def test_langgraph_read_only_recommendation_completes():
    result = build().invoke(initial_state([item()]))
    assert result["stage"] == WorkflowStage.RECOMMENDATION_READY.value
    assert result["recommendation"].evidence_ids == ("ev-1",)


def test_langgraph_write_creates_approval_proposal_only():
    result = build().invoke(initial_state([item()], action=True))
    assert result["stage"] == WorkflowStage.AWAITING_APPROVAL.value
    assert result["action_plan"].payload == {"account_ref": "SYNTH-1"}


def test_langgraph_low_confidence_evidence_routes_to_review():
    result = build().invoke(initial_state([item(confidence=0.2)]))
    assert result["stage"] == WorkflowStage.NEEDS_REVIEW.value
    assert result["reason"] == "evidence_below_confidence_threshold"


def test_langgraph_rejects_cross_tenant_evidence():
    other = "22222222-2222-4222-8222-222222222222"
    with pytest.raises(PermissionError, match="cross_tenant_evidence_rejected"):
        build().invoke(initial_state([item(tenant=other)]))
