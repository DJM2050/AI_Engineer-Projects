from datetime import date
from decimal import Decimal

import pytest

from clientops.identity import AuthenticatedPrincipal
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
            budget_limit_usd=1, estimated_cost_usd=0.1,
        )
    with pytest.raises(ValueError, match="invalid_model_budget_reservation"):
        store.reserve(
            principal(), trace_id="trace-b", period_start=date(2027, 1, 1),
            budget_limit_usd=1, estimated_cost_usd=0,
        )


def test_stale_reservation_cleanup_requires_budget_admin_scope():
    store = PostgresModelBudgetStore("postgresql://local")
    with pytest.raises(PermissionError, match="required_scope_missing"):
        store.expire_stale(principal(), period_start=date(2027, 1, 1))
