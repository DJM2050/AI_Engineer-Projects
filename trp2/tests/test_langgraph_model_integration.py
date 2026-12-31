import json

import pytest

from clientops.agent_runtime import ActionRuntime
from clientops.identity import AuthenticatedPrincipal
from clientops.langgraph_adapter import build_langgraph_workflow
from clientops.model_gateway import (
    DataClassification,
    ModelGateway,
    ModelResponse,
    ModelRoute,
)
from clientops.model_recommender import ModelBackedRecommender
from clientops.orchestration import EvidenceItem, WorkflowStage
from clientops.policy import ToolDefinition, ToolPolicy

pytest.importorskip("langgraph")


TENANT = "11111111-1111-4111-8111-111111111111"


class FakeProvider:
    def __init__(self):
        self.calls = 0

    def complete(self, model_name, prompt, max_output_tokens):
        self.calls += 1
        result = {
            "summary": "Onboarding is ready based on the cited evidence.",
            "confidence": 0.93,
            "evidence_ids": ["ev-1"],
            "action_tool": "crm.account.upsert",
            "action_payload": {"account_ref": "SYNTH-1001"},
        }
        return ModelResponse(json.dumps(result), 120, 90)


class Retriever:
    def retrieve(self, principal, query):
        return [
            EvidenceItem(
                "ev-1", principal.tenant_id, "Verified onboarding document.",
                0.98, "synthetic://onboarding/1",
            )
        ]


def test_langgraph_can_use_model_gateway_without_bypassing_action_policy():
    principal = AuthenticatedPrincipal(
        "model-user", TENANT,
        frozenset({"model:invoke", "crm:write", "actions:execute"}),
    )
    provider = FakeProvider()
    route = ModelRoute(
        "synthetic-model", "mock", 1, 1, 10000,
        frozenset({DataClassification.INTERNAL}),
    )
    gateway = ModelGateway((route,), {"mock": provider})
    recommender = ModelBackedRecommender(
        gateway, principal, model_name="synthetic-model",
    )
    policy = ToolPolicy((
        ToolDefinition("crm.account.upsert", "crm:write", "write"),
    ))
    graph = build_langgraph_workflow(ActionRuntime(policy))
    result = graph.invoke({
        "principal": principal,
        "case_id": "case-model-1",
        "request": "Assess onboarding readiness.",
        "retriever": Retriever(),
        "recommender": recommender,
        "budget": __import__("clientops.policy", fromlist=["ExecutionBudget"]).ExecutionBudget(5, 4000),
        "estimated_tokens": 250,
    })
    assert provider.calls == 1
    assert result["stage"] == WorkflowStage.AWAITING_APPROVAL.value
    assert result["action_plan"].payload == {"account_ref": "SYNTH-1001"}
