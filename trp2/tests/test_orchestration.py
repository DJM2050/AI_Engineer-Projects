from clientops.agent_runtime import ActionRuntime
from clientops.identity import AuthenticatedPrincipal
from clientops.orchestration import (
    EvidenceFirstOrchestrator,
    EvidenceItem,
    Recommendation,
    WorkflowStage,
)
from clientops.policy import ExecutionBudget, ToolDefinition, ToolPolicy


def principal(tenant="11111111-1111-4111-8111-111111111111"):
    return AuthenticatedPrincipal(
        subject="requester", tenant_id=tenant,
        scopes=frozenset({"crm:write", "actions:approve", "actions:execute"}),
    )


class Retriever:
    def __init__(self, evidence):
        self.evidence = evidence

    def retrieve(self, principal, query):
        return self.evidence


class Recommender:
    def __init__(self, recommendation):
        self.recommendation = recommendation

    def recommend(self, request, evidence):
        return self.recommendation


def orchestrator():
    policy = ToolPolicy((ToolDefinition("crm.account.upsert", "crm:write", "write"),))
    return EvidenceFirstOrchestrator(action_runtime=ActionRuntime(policy))


def evidence(tenant="11111111-1111-4111-8111-111111111111", confidence=0.95):
    return EvidenceItem("ev-1", tenant, "Verified onboarding evidence", confidence, "doc://ev-1")


def recommendation(action=False, evidence_ids=("ev-1",), confidence=0.9):
    return Recommendation(
        "Account onboarding is complete.", confidence, evidence_ids,
        "crm.account.upsert" if action else None,
        {"account_ref": "SYNTH-1001", "status": "ready"} if action else None,
    )


def run(orch, evidence_items, rec):
    return orch.run(
        principal(), case_id="case-1", request="Assess onboarding readiness",
        retriever=Retriever(evidence_items), recommender=Recommender(rec),
        budget=ExecutionBudget(4, 3000), estimated_tokens=180,
    )


def test_grounded_read_only_recommendation_is_ready():
    state = run(orchestrator(), [evidence()], recommendation())
    assert state.stage == WorkflowStage.RECOMMENDATION_READY
    assert state.evidence[0].evidence_id == "ev-1"


def test_missing_evidence_routes_to_review():
    state = run(orchestrator(), [], recommendation())
    assert state.stage == WorkflowStage.NEEDS_REVIEW
    assert state.reason == "no_retrievable_evidence"


def test_cross_tenant_evidence_fails_closed():
    other = "22222222-2222-4222-8222-222222222222"
    try:
        run(orchestrator(), [evidence(other)], recommendation())
    except PermissionError as exc:
        assert str(exc) == "cross_tenant_evidence_rejected"
    else:
        raise AssertionError("cross-tenant evidence should be rejected")


def test_ungrounded_recommendation_routes_to_review():
    state = run(orchestrator(), [evidence()], recommendation(evidence_ids=("missing",)))
    assert state.stage == WorkflowStage.NEEDS_REVIEW
    assert state.reason == "recommendation_not_grounded_in_retrieved_evidence"


def test_write_recommendation_creates_approval_proposal_only():
    state = run(orchestrator(), [evidence()], recommendation(action=True))
    assert state.stage == WorkflowStage.AWAITING_APPROVAL
    assert state.action_plan is not None
    assert state.action_plan.payload["status"] == "ready"


def test_low_confidence_evidence_routes_to_review():
    state = run(orchestrator(), [evidence(confidence=0.4)], recommendation())
    assert state.stage == WorkflowStage.NEEDS_REVIEW
    assert state.reason == "evidence_below_confidence_threshold"
