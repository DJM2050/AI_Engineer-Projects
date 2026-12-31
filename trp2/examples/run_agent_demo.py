"""Run the synthetic ClientOps evidence → approval → mock CRM demo."""
from __future__ import annotations

import json
from dataclasses import asdict

from clientops.agent_runtime import ActionRuntime
from clientops.connectors import MockCRM
from clientops.chunking import SourceDocument, chunk_source_document
from clientops.identity import AuthenticatedPrincipal
from clientops.orchestration import (
    EvidenceFirstOrchestrator,
    Recommendation,
)
from clientops.policy import ExecutionBudget, ToolDefinition, ToolPolicy
from clientops.retrieval import BM25Retriever


TENANT = "11111111-1111-4111-8111-111111111111"


def principal(subject: str, scopes: set[str]) -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(subject, TENANT, frozenset(scopes))


class DeterministicDemoRecommender:
    def recommend(self, request, evidence):
        return Recommendation(
            summary="Onboarding evidence is complete; propose the CRM lifecycle update.",
            confidence=0.94,
            evidence_ids=("SYNTH-DOC-001#chunk-0000:v1",),
            action_tool="crm.account.upsert",
            action_payload={
                "account_ref": "SYNTH-1001",
                "fields": {"lifecycle_status": "onboarding_ready"},
            },
        )


def main() -> None:
    requester = principal("demo-requester", {"crm:write", "actions:execute"})
    approver = principal("demo-approver", {"actions:approve"})
    policy = ToolPolicy((
        ToolDefinition("crm.account.upsert", "crm:write", "write"),
    ))
    action_runtime = ActionRuntime(policy)
    workflow = EvidenceFirstOrchestrator(action_runtime=action_runtime)

    state = workflow.run(
        requester,
        case_id="SYNTH-CASE-001",
        request="Assess onboarding readiness for account SYNTH-1001.",
        retriever=BM25Retriever(chunk_source_document(
            SourceDocument(
                document_id="SYNTH-DOC-001",
                tenant_id=TENANT,
                version=1,
                content="Northstar customer onboarding documents are complete and validated.",
                source_ref="synthetic://northstar/onboarding/SYNTH-DOC-001",
                source_confidence=0.98,
            ),
            max_words=100,
            overlap_words=10,
        )),
        recommender=DeterministicDemoRecommender(),
        budget=ExecutionBudget(max_tool_calls=5, max_estimated_tokens=4000),
        estimated_tokens=250,
    )
    if state.action_plan is None:
        raise RuntimeError(f"demo_did_not_propose_action: {state.reason}")

    plan = state.action_plan
    action_runtime.approve(
        approver,
        approval_id=plan.approval_id,
        payload=plan.payload,
    )
    crm = MockCRM()
    receipt = action_runtime.execute(
        lambda payload, key: crm.upsert_account(
            payload["account_ref"], payload["fields"], key,
        ),
        approval_id=plan.approval_id,
        principal=requester,
        payload=plan.payload,
    )
    print(json.dumps({
        "workflow_stage": state.stage.value,
        "recommendation": state.recommendation.summary,
        "evidence_ids": [item.evidence_id for item in state.evidence],
        "approval_status": "approved_and_consumed",
        "connector_receipt": asdict(receipt.result),
    }, indent=2))


if __name__ == "__main__":
    main()
