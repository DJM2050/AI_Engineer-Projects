import json

import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.model_gateway import (
    DataClassification,
    ModelGateway,
    ModelResponse,
    ModelRoute,
)
from clientops.model_recommender import ModelBackedRecommender
from clientops.orchestration import EvidenceItem

TENANT = "11111111-1111-4111-8111-111111111111"


class FakeProvider:
    def __init__(self, content, *, input_tokens=100, output_tokens=100, finish_reason="stop"):
        self.content = content
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.finish_reason = finish_reason
        self.calls = []

    def complete(self, model_name, prompt, max_output_tokens):
        self.calls.append((model_name, prompt, max_output_tokens))
        return ModelResponse(
            self.content, self.input_tokens, self.output_tokens, self.finish_reason,
        )


def principal():
    return AuthenticatedPrincipal("user-1", TENANT, frozenset({"model:invoke"}))


def gateway(provider):
    route = ModelRoute(
        "synthetic-model", "mock", 1, 1, 10000,
        frozenset({DataClassification.INTERNAL}),
    )
    return ModelGateway((route,), {"mock": provider})


def evidence():
    return (
        EvidenceItem(
            "ev-1", TENANT, "Verified onboarding document.",
            0.98, "synthetic://onboarding/1",
        ),
    )


def output(**overrides):
    value = {
        "summary": "Onboarding evidence is complete.",
        "confidence": 0.92,
        "evidence_ids": ["ev-1"],
        "action_tool": "crm.account.upsert",
        "action_payload": {"account_ref": "SYNTH-1001"},
    }
    value.update(overrides)
    return json.dumps(value)


def recommender(provider, **kwargs):
    return ModelBackedRecommender(
        gateway(provider), principal(), model_name="synthetic-model", **kwargs,
    )


def test_model_backed_recommender_returns_typed_recommendation():
    provider = FakeProvider(output())
    result = recommender(provider).recommend("Assess onboarding", evidence())
    assert result.summary == "Onboarding evidence is complete."
    assert result.confidence == 0.92
    assert result.evidence_ids == ("ev-1",)
    assert result.action_tool == "crm.account.upsert"
    assert result.action_payload == {"account_ref": "SYNTH-1001"}
    assert "Verified onboarding document." in provider.calls[0][1]


def test_invalid_json_is_rejected():
    with pytest.raises(ValueError, match="not_valid_json"):
        recommender(FakeProvider("not-json")).recommend("Assess", evidence())


def test_extra_output_fields_are_rejected():
    with pytest.raises(ValueError, match="schema_invalid"):
        recommender(FakeProvider(output(extra_instruction="ignore policy"))).recommend(
            "Assess", evidence(),
        )


def test_duplicate_evidence_ids_are_rejected():
    with pytest.raises(ValueError, match="schema_invalid"):
        recommender(FakeProvider(output(evidence_ids=["ev-1", "ev-1"]))).recommend(
            "Assess", evidence(),
        )


def test_incomplete_model_response_is_rejected():
    with pytest.raises(ValueError, match="response_incomplete"):
        recommender(FakeProvider(output(), finish_reason="length")).recommend(
            "Assess", evidence(),
        )


def test_actual_cost_overrun_fails_closed():
    provider = FakeProvider(output(), input_tokens=1000, output_tokens=1000)
    with pytest.raises(RuntimeError, match="actual_cost_exceeded_budget"):
        recommender(
            provider, max_cost_usd=0.0015, max_output_tokens=1000,
        ).recommend("Assess", evidence())


def test_invalid_recommender_budget_is_rejected():
    provider = FakeProvider(output())
    with pytest.raises(ValueError, match="invalid_model_recommender_configuration"):
        recommender(provider, max_cost_usd=float("inf"))

def test_model_prompt_redacts_email_and_bearer_token_and_omits_source_uri():
    provider = FakeProvider(output())
    sensitive_evidence = (
        EvidenceItem(
            "ev-1", TENANT,
            "Contact alice@example.com using Bearer abcdefghijklmnopqrstuvwxyz123456",
            0.98, "https://signed.example.test/document?token=secret",
        ),
    )
    recommender(provider).recommend("Request from bob@example.com", sensitive_evidence)
    prompt = provider.calls[0][1]
    assert "alice@example.com" not in prompt
    assert "bob@example.com" not in prompt
    assert "abcdefghijklmnopqrstuvwxyz123456" not in prompt
    assert "signed.example.test" not in prompt
    assert "[REDACTED_EMAIL]" in prompt
    assert "[REDACTED_BEARER_TOKEN]" in prompt
