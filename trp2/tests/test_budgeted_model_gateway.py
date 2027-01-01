from datetime import UTC, datetime

import pytest

from clientops.budgeted_model_gateway import BudgetedModelGateway
from clientops.identity import AuthenticatedPrincipal
from clientops.model_gateway import (
    DataClassification,
    ModelGateway,
    ModelProviderOutcomeUnknown,
    ModelProviderRejected,
    ModelRequest,
    ModelResponse,
    ModelRoute,
)

TENANT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


class FakeProvider:
    def __init__(self, response=None, error=None):
        self.response = response or ModelResponse("Synthetic answer", 100, 40)
        self.error = error
        self.calls = 0

    def complete(self, model_name, prompt, max_output_tokens):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


class FakeBudgetStore:
    def __init__(self, error=None):
        self.error = error
        self.reservations = []
        self.inference_starts = []
        self.settlements = []
        self.releases = []

    def reserve(self, principal, **kwargs):
        self.reservations.append(kwargs)
        if self.error:
            raise self.error
        return "reservation-1"

    def mark_inference_started(self, principal, **kwargs):
        self.inference_starts.append(kwargs)

    def settle(self, principal, **kwargs):
        self.settlements.append(kwargs)
        return "usage-event-1"

    def release(self, principal, **kwargs):
        self.releases.append(kwargs)
        return True


def principal(scopes=frozenset({"model:invoke"})):
    return AuthenticatedPrincipal("user-1", TENANT, scopes)


def request(**overrides):
    values = {
        "tenant_id": TENANT,
        "subject": "user-1",
        "model_name": "synthetic-model",
        "prompt": "Summarize synthetic customer evidence.",
        "estimated_input_tokens": 100,
        "max_output_tokens": 50,
        "max_cost_usd": 0.01,
        "classification": DataClassification.INTERNAL,
        "trace_id": "budgeted-trace-001",
    }
    values.update(overrides)
    return ModelRequest(**values)


def gateway(provider):
    route = ModelRoute(
        "synthetic-model", "mock-provider", 1.0, 2.0, 1000,
        frozenset({DataClassification.PUBLIC, DataClassification.INTERNAL}),
    )
    return ModelGateway((route,), {"mock-provider": provider})


def test_budgeted_gateway_reserves_before_inference_and_settles_actual_usage():
    provider = FakeProvider()
    budget_store = FakeBudgetStore()
    budgeted = BudgetedModelGateway(
        gateway(provider),
        budget_store,
        clock=lambda: datetime(2027, 1, 1, 12, 0, tzinfo=UTC),
    )
    result = budgeted.invoke(principal(), request())
    assert result.response.content == "Synthetic answer"
    assert budget_store.reservations[0]["period_start"].isoformat() == "2027-01-01"
    assert budget_store.reservations[0]["allow_existing_pending"] is False
    assert budget_store.inference_starts == [{"reservation_id": "reservation-1"}]
    assert budget_store.settlements[0]["usage"] == result.usage
    assert budget_store.settlements[0]["classification"] == DataClassification.INTERNAL
    assert budget_store.releases == []
    assert provider.calls == 1


def test_budget_denial_prevents_provider_invocation():
    provider = FakeProvider()
    store = FakeBudgetStore(PermissionError("tenant_model_budget_exceeded"))
    budgeted = BudgetedModelGateway(gateway(provider), store)
    with pytest.raises(PermissionError, match="tenant_model_budget_exceeded"):
        budgeted.invoke(principal(), request())
    assert provider.calls == 0
    assert store.settlements == []


def test_definite_provider_rejection_releases_reservation():
    provider = FakeProvider(error=ModelProviderRejected("provider_rejected_before_inference"))
    store = FakeBudgetStore()
    budgeted = BudgetedModelGateway(gateway(provider), store)
    with pytest.raises(ModelProviderRejected):
        budgeted.invoke(principal(), request())
    assert store.inference_starts == [{"reservation_id": "reservation-1"}]
    assert store.releases == [{
        "reservation_id": "reservation-1", "confirmed_not_billable": True,
    }]
    assert store.settlements == []


def test_ambiguous_provider_outcome_keeps_reservation_for_reconciliation():
    provider = FakeProvider(error=TimeoutError("provider timeout"))
    store = FakeBudgetStore()
    budgeted = BudgetedModelGateway(gateway(provider), store)
    with pytest.raises(ModelProviderOutcomeUnknown):
        budgeted.invoke(principal(), request())
    assert store.inference_starts == [{"reservation_id": "reservation-1"}]
    assert store.releases == []
    assert store.settlements == []


def test_budgeted_gateway_rejects_replayed_pending_trace_before_provider_call():
    provider = FakeProvider()
    store = FakeBudgetStore(PermissionError("model_budget_trace_id_in_progress"))
    budgeted = BudgetedModelGateway(gateway(provider), store)
    with pytest.raises(PermissionError, match="trace_id_in_progress"):
        budgeted.invoke(principal(), request())
    assert provider.calls == 0


def test_budgeted_gateway_checks_principal_before_reserving():
    provider = FakeProvider()
    store = FakeBudgetStore()
    budgeted = BudgetedModelGateway(gateway(provider), store)
    with pytest.raises(PermissionError, match="principal_mismatch"):
        budgeted.invoke(principal(), request(subject="another-user"))
    assert store.reservations == []
    assert provider.calls == 0


def test_budgeted_gateway_rejects_naive_clock_before_reserving():
    provider = FakeProvider()
    store = FakeBudgetStore()
    budgeted = BudgetedModelGateway(
        gateway(provider), store, clock=lambda: datetime(2027, 1, 1, 12, 0),
    )
    with pytest.raises(ValueError, match="timezone_aware"):
        budgeted.invoke(principal(), request())
    assert store.reservations == []
