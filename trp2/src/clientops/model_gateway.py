"""Provider-neutral model gateway with route, data-classification and cost controls."""
from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from clientops.identity import AuthenticatedPrincipal


class DataClassification(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


@dataclass(frozen=True)
class ModelRoute:
    model_name: str
    provider_name: str
    input_cost_per_million: float
    output_cost_per_million: float
    max_context_tokens: int
    allowed_classifications: frozenset[DataClassification]


@dataclass(frozen=True)
class ModelRequest:
    tenant_id: str
    subject: str
    model_name: str
    prompt: str
    estimated_input_tokens: int
    max_output_tokens: int
    max_cost_usd: float
    classification: DataClassification
    trace_id: str


@dataclass(frozen=True)
class ModelResponse:
    content: str
    input_tokens: int
    output_tokens: int
    finish_reason: str = "stop"


@dataclass(frozen=True)
class ModelUsage:
    model_name: str
    provider_name: str
    trace_id: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    budget_exceeded: bool


@dataclass(frozen=True)
class ModelResult:
    response: ModelResponse
    usage: ModelUsage


class ModelProviderRejected(RuntimeError):
    """Provider confirmed the request was rejected before billable inference."""


class ModelProviderOutcomeUnknown(RuntimeError):
    """Provider outcome is ambiguous; retain the reservation for reconciliation."""


class ModelProviderResponseError(RuntimeError):
    """Provider returned a response with invalid or out-of-policy usage."""


class ModelProvider(Protocol):
    def complete(
        self, model_name: str, prompt: str, max_output_tokens: int
    ) -> ModelResponse: ...


class ModelGateway:
    """Invoke only explicitly configured model routes and enforce request budgets."""

    def __init__(
        self,
        routes: tuple[ModelRoute, ...],
        providers: dict[str, ModelProvider],
    ) -> None:
        self._routes = {route.model_name: route for route in routes}
        if len(self._routes) != len(routes):
            raise ValueError("duplicate_model_route")
        self._providers = providers
        for route in routes:
            if (
                not route.model_name.strip()
                or not route.provider_name.strip()
                or route.max_context_tokens < 1
                or not math.isfinite(route.input_cost_per_million)
                or not math.isfinite(route.output_cost_per_million)
                or route.input_cost_per_million < 0
                or route.output_cost_per_million < 0
                or not route.allowed_classifications
            ):
                raise ValueError("invalid_model_route")

    def estimate_cost(self, request: ModelRequest) -> float:
        if not request.prompt.strip() or not request.trace_id.strip():
            raise ValueError("model_prompt_and_trace_required")
        if (
            request.estimated_input_tokens < 1
            or request.max_output_tokens < 1
            or not math.isfinite(request.max_cost_usd)
            or request.max_cost_usd <= 0
        ):
            raise ValueError("invalid_model_request_budget")
        route = self._routes.get(request.model_name)
        if route is None:
            raise PermissionError("model_route_not_allowlisted")
        if request.classification not in route.allowed_classifications:
            raise PermissionError("model_data_classification_not_permitted")
        if request.estimated_input_tokens + request.max_output_tokens > route.max_context_tokens:
            raise PermissionError("model_context_budget_exceeded")
        if self._providers.get(route.provider_name) is None:
            raise RuntimeError("model_provider_not_configured")
        estimated_cost = (
            request.estimated_input_tokens * route.input_cost_per_million
            + request.max_output_tokens * route.output_cost_per_million
        ) / 1_000_000
        if estimated_cost > request.max_cost_usd:
            raise PermissionError("estimated_model_cost_exceeds_budget")
        return estimated_cost

    def invoke(
        self, principal: AuthenticatedPrincipal, request: ModelRequest
    ) -> ModelResult:
        principal.require("model:invoke")
        if principal.tenant_id != request.tenant_id or principal.subject != request.subject:
            raise PermissionError("model_request_principal_mismatch")
        self.estimate_cost(request)
        route = self._routes[request.model_name]
        provider = self._providers[route.provider_name]
        try:
            response = provider.complete(
                route.model_name, request.prompt, request.max_output_tokens
            )
        except ModelProviderRejected:
            raise
        except ModelProviderOutcomeUnknown:
            raise
        except Exception as exc:
            raise ModelProviderOutcomeUnknown("model_provider_outcome_unknown") from exc
        if not isinstance(response, ModelResponse):
            raise ModelProviderResponseError("provider_returned_invalid_response")
        if (
            not isinstance(response.content, str)
            or not isinstance(response.finish_reason, str)
            or not isinstance(response.input_tokens, int)
            or isinstance(response.input_tokens, bool)
            or not isinstance(response.output_tokens, int)
            or isinstance(response.output_tokens, bool)
        ):
            raise ModelProviderResponseError("provider_returned_invalid_response_shape")
        if response.input_tokens < 0 or response.output_tokens < 0:
            raise ModelProviderResponseError("provider_returned_invalid_token_usage")
        if (
            response.input_tokens + response.output_tokens > route.max_context_tokens
            or response.output_tokens > request.max_output_tokens
        ):
            raise ModelProviderResponseError("provider_usage_exceeded_model_limits")

        actual_cost = (
            response.input_tokens * route.input_cost_per_million
            + response.output_tokens * route.output_cost_per_million
        ) / 1_000_000
        usage = ModelUsage(
            model_name=route.model_name,
            provider_name=route.provider_name,
            trace_id=request.trace_id,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            cost_usd=actual_cost,
            budget_exceeded=actual_cost > request.max_cost_usd,
        )
        return ModelResult(response=response, usage=usage)
