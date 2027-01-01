from datetime import date
from decimal import Decimal

import pytest

from clientops.identity import AuthenticatedPrincipal
from clientops.model_gateway import DataClassification, ModelUsage
from clientops.postgres_model_budget import PostgresModelBudgetStore, _money


def principal(scopes=frozenset({"model:invoke"})):
    return AuthenticatedPrincipal(
        "budget-user", "11111111-1111-4111-8111-111111111111", scopes,
    )


def test_money_uses_eight_decimal_places_and_rejects_invalid_values():
    assert _money(0.123456789) == Decimal("0.12345679")
    with pytest.raises(ValueError, match="invalid_usd_amount"):
        _money(-0.01)
    with pytest.raises(ValueError, match="invalid_usd_amount"):
        _money(float("nan"))


def test_store_requires_connection_string():
    with pytest.raises(ValueError, match="connection_string"):
        PostgresModelBudgetStore("")


def test_reservation_validates_period_and_estimated_cost_before_database_access():
    store = PostgresModelBudgetStore("postgresql://local")
    with pytest.raises(ValueError, match="invalid_model_budget_reservation"):
        store.reserve(
            principal(), trace_id="trace-a", period_start=date(2027, 1, 2),
            estimated_cost_usd=0.1,
        )
    with pytest.raises(ValueError, match="invalid_model_budget_reservation"):
        store.reserve(
            principal(), trace_id="trace-b", period_start=date(2027, 1, 1),
            estimated_cost_usd=0,
        )


def test_stale_reservation_cleanup_requires_budget_admin_scope():
    store = PostgresModelBudgetStore("postgresql://local")
    with pytest.raises(PermissionError, match="required_scope_missing"):
        store.expire_stale(principal(), period_start=date(2027, 1, 1))


def test_invalid_usage_is_rejected_before_database_access():
    store = PostgresModelBudgetStore("postgresql://local")
    usage = ModelUsage(
        model_name="synthetic-model", provider_name="mock", trace_id="trace-1",
        input_tokens=-1, output_tokens=1, cost_usd=0.01, budget_exceeded=False,
    )
    with pytest.raises(ValueError, match="invalid_model_usage_record"):
        store.settle(
            principal(), reservation_id="00000000-0000-4000-8000-000000000001",
            usage=usage, classification=DataClassification.INTERNAL,
        )


def test_budget_limit_configuration_requires_admin_scope_and_first_of_month():
    store = PostgresModelBudgetStore("postgresql://local")
    with pytest.raises(PermissionError, match="required_scope_missing"):
        store.configure_budget(
            principal(), period_start=date(2027, 1, 1), budget_limit_usd=1,
        )
    admin = principal(frozenset({"model:budget:manage"}))
    with pytest.raises(ValueError, match="invalid_model_budget_period"):
        store.configure_budget(
            admin, period_start=date(2027, 1, 2), budget_limit_usd=1,
        )
