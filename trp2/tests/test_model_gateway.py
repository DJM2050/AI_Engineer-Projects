import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.model_gateway import (
    DataClassification,
    ModelGateway,
    ModelRequest,
    ModelResponse,
    ModelRoute,
)

TENANT = "11111111-1111-4111-8111-111111111111"


class FakeProvider:
    def __init__(self, response=None):
        self.response = response or ModelResponse("Synthetic answer", 100, 40)
        self.calls = []

    def complete(self, model_name, prompt, max_output_tokens):
        self.calls.append((model_name, prompt, max_output_tokens))
        return self.response


def principal(scopes=frozenset({"model:invoke"}), subject="user-1"):
    return AuthenticatedPrincipal(subject, TENANT, scopes)


def route(
    *,
    input_price=1.0,
    output_price=2.0,
    classifications=frozenset({DataClassification.PUBLIC, DataClassification.INTERNAL}),
    context=1000,
):
    return ModelRoute(
        "synthetic-model", "mock-provider", input_price, output_price,
        context, classifications,
    )


def request(**overrides):
    values = {
        "tenant_id": TENANT,
        "subject": "user-1",
        "model_name": "synthetic-model",
        "prompt": "Summarize the synthetic account evidence.",
        "estimated_input_tokens": 100,
        "max_output_tokens": 50,
        "max_cost_usd": 0.01,
        "classification": DataClassification.INTERNAL,
        "trace_id": "trace-001",
    }
    values.update(overrides)
    return ModelRequest(**values)


def test_gateway_invokes_allowlisted_provider_and_records_cost():
    provider = FakeProvider(ModelResponse("Synthetic answer", 100, 40))
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    result = gateway.invoke(principal(), request())
    assert result.response.content == "Synthetic answer"
    assert result.usage.input_tokens == 100
    assert result.usage.output_tokens == 40
    assert result.usage.cost_usd == pytest.approx(0.00018)
    assert result.usage.budget_exceeded is False
    assert len(provider.calls) == 1


def test_unknown_model_route_is_denied_without_provider_call():
    provider = FakeProvider()
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    with pytest.raises(PermissionError, match="route_not_allowlisted"):
        gateway.invoke(principal(), request(model_name="unapproved-model"))
    assert provider.calls == []


def test_missing_model_scope_is_denied():
    provider = FakeProvider()
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    with pytest.raises(PermissionError, match="required_scope_missing"):
        gateway.invoke(principal(frozenset()), request())
    assert provider.calls == []


def test_model_request_must_match_principal_tenant_and_subject():
    provider = FakeProvider()
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    with pytest.raises(PermissionError, match="principal_mismatch"):
        gateway.invoke(principal(), request(subject="other-user"))
    assert provider.calls == []


def test_restricted_data_is_blocked_by_route_classification():
    provider = FakeProvider()
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    with pytest.raises(PermissionError, match="classification_not_permitted"):
        gateway.invoke(
            principal(), request(classification=DataClassification.RESTRICTED),
        )
    assert provider.calls == []


def test_context_budget_is_enforced_before_provider_call():
    provider = FakeProvider()
    gateway = ModelGateway((route(context=120),), {"mock-provider": provider})
    with pytest.raises(PermissionError, match="context_budget_exceeded"):
        gateway.invoke(
            principal(), request(estimated_input_tokens=100, max_output_tokens=50),
        )
    assert provider.calls == []


def test_estimated_cost_budget_is_enforced_before_provider_call():
    provider = FakeProvider()
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    with pytest.raises(PermissionError, match="estimated_model_cost_exceeds_budget"):
        gateway.invoke(principal(), request(max_cost_usd=0.00001))
    assert provider.calls == []


def test_provider_cannot_exceed_requested_output_token_limit():
    provider = FakeProvider(ModelResponse("Too long", 100, 51))
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    with pytest.raises(RuntimeError, match="provider_usage_exceeded_model_limits"):
        gateway.invoke(principal(), request())


def test_negative_provider_usage_is_rejected():
    provider = FakeProvider(ModelResponse("Bad usage", -1, 1))
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    with pytest.raises(RuntimeError, match="invalid_token_usage"):
        gateway.invoke(principal(), request())


def test_actual_cost_overrun_is_reported_after_provider_call():
    provider = FakeProvider(ModelResponse("Answer", 10, 1))
    gateway = ModelGateway(
        (route(input_price=100, output_price=100),),
        {"mock-provider": provider},
    )
    result = gateway.invoke(
        principal(),
        request(estimated_input_tokens=1, max_output_tokens=1, max_cost_usd=0.0005),
    )
    assert result.usage.budget_exceeded is True


def test_invalid_route_configuration_is_rejected():
    with pytest.raises(ValueError, match="invalid_model_route"):
        ModelGateway(
            (ModelRoute("bad", "mock", -1, 1, 100, frozenset({DataClassification.PUBLIC})),),
            {"mock": FakeProvider()},
        )


@pytest.mark.parametrize(
    "response",
    [
        ModelResponse(123, 10, 5),
        ModelResponse("Bad token types", True, 5),
        ModelResponse("Bad token types", 10, False),
        ModelResponse("Bad finish reason", 10, 5, finish_reason=None),
    ],
)
def test_provider_response_shape_is_validated_before_usage_accounting(response):
    provider = FakeProvider(response)
    gateway = ModelGateway((route(),), {"mock-provider": provider})
    with pytest.raises(RuntimeError, match="invalid_response_shape"):
        gateway.invoke(principal(), request())
    assert len(provider.calls) == 1
