"""Monthly-budget-enforced wrapper for the provider-neutral model gateway."""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Protocol

from clientops.identity import AuthenticatedPrincipal
from clientops.model_gateway import (
    DataClassification,
    ModelGateway,
    ModelProviderOutcomeUnknown,
    ModelProviderRejected,
    ModelProviderResponseError,
    ModelRequest,
    ModelResult,
    ModelUsage,
)


class ModelBudgetStore(Protocol):
    def reserve(
        self,
        principal: AuthenticatedPrincipal,
        *,
        trace_id: str,
        period_start: date,
        estimated_cost_usd: float,
        allow_existing_pending: bool = True,
    ) -> str: ...

    def mark_inference_started(
        self, principal: AuthenticatedPrincipal, *, reservation_id: str
    ) -> None: ...

    def settle(
        self,
        principal: AuthenticatedPrincipal,
        *,
        reservation_id: str,
        usage: ModelUsage,
        classification: DataClassification,
    ) -> str: ...

    def release(
        self,
        principal: AuthenticatedPrincipal,
        *,
        reservation_id: str,
        confirmed_not_billable: bool = False,
    ) -> bool: ...


class BudgetedModelGateway:
    """Reserve tenant budget before inference and settle only verified provider usage.

    Ambiguous provider outcomes and invalid provider usage keep their reservation in-flight for
    administrator reconciliation. Only an adapter's explicit ModelProviderRejected signal releases immediately.
    """

    def __init__(
        self,
        gateway: ModelGateway,
        budget_store: ModelBudgetStore,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.gateway = gateway
        self.budget_store = budget_store
        self.clock = clock or (lambda: datetime.now(UTC))

    def invoke(
        self,
        principal: AuthenticatedPrincipal,
        request: ModelRequest,
    ) -> ModelResult:
        principal.require("model:invoke")
        if principal.tenant_id != request.tenant_id or principal.subject != request.subject:
            raise PermissionError("model_request_principal_mismatch")
        estimated_cost = self.gateway.estimate_cost(request)
        if estimated_cost <= 0:
            raise ValueError("budgeted_model_route_requires_positive_cost_estimate")
        now = self.clock()
        if now.tzinfo is None:
            raise ValueError("budget_clock_must_be_timezone_aware")
        period_start = now.astimezone(UTC).date().replace(day=1)
        reservation_id = self.budget_store.reserve(
            principal,
            trace_id=request.trace_id,
            period_start=period_start,
            estimated_cost_usd=estimated_cost,
            allow_existing_pending=False,
        )
        self.budget_store.mark_inference_started(
            principal, reservation_id=reservation_id,
        )
        try:
            result = self.gateway.invoke(principal, request)
        except ModelProviderRejected:
            self.budget_store.release(
                principal,
                reservation_id=reservation_id,
                confirmed_not_billable=True,
            )
            raise
        except (ModelProviderOutcomeUnknown, ModelProviderResponseError):
            raise
        self.budget_store.settle(
            principal,
            reservation_id=reservation_id,
            usage=result.usage,
            classification=request.classification,
        )
        return result
