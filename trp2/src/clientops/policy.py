"""Deterministic policy gate for agent tool calls; no tools are executed here."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol


class PrincipalLike(Protocol):
    def require(self, scope: str) -> None: ...


RiskClass = Literal["read", "write", "sensitive"]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    required_scope: str
    risk: RiskClass
    approval_required: bool = False

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.required_scope.strip():
            raise ValueError("tool_name_and_scope_required")
        if self.risk not in {"read", "write", "sensitive"}:
            raise ValueError("unsupported_tool_risk_class")


@dataclass(frozen=True)
class ExecutionBudget:
    max_tool_calls: int
    max_estimated_tokens: int
    calls_used: int = 0
    estimated_tokens_used: int = 0

    def __post_init__(self) -> None:
        values = (self.max_tool_calls, self.max_estimated_tokens,
                  self.calls_used, self.estimated_tokens_used)
        if any(value < 0 for value in values):
            raise ValueError("budget_values_must_be_non_negative")
        if self.calls_used > self.max_tool_calls:
            raise ValueError("tool_call_budget_exceeded")
        if self.estimated_tokens_used > self.max_estimated_tokens:
            raise ValueError("token_budget_exceeded")


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    requires_human_approval: bool
    reason: str


class ToolPolicy:
    """Explicit allowlist; unknown tools and missing scopes are denied by default."""

    def __init__(self, definitions: tuple[ToolDefinition, ...]):
        self._definitions = {item.name: item for item in definitions}
        if len(self._definitions) != len(definitions):
            raise ValueError("duplicate_tool_definition")

    def require_tool_scope(self, principal: PrincipalLike, tool_name: str) -> None:
        """Re-check the tool-specific scope at the execution boundary."""
        definition = self._definitions.get(tool_name)
        if definition is None:
            raise PermissionError("tool_not_allowlisted")
        principal.require(definition.required_scope)

    def evaluate(
        self, principal: PrincipalLike, tool_name: str,
        budget: ExecutionBudget, estimated_tokens: int,
    ) -> PolicyDecision:
        if estimated_tokens < 0:
            return PolicyDecision(False, False, "invalid_token_estimate")
        definition = self._definitions.get(tool_name)
        if definition is None:
            return PolicyDecision(False, False, "tool_not_allowlisted")
        if budget.calls_used >= budget.max_tool_calls:
            return PolicyDecision(False, False, "tool_call_budget_exhausted")
        if budget.estimated_tokens_used + estimated_tokens > budget.max_estimated_tokens:
            return PolicyDecision(False, False, "token_budget_exhausted")
        try:
            principal.require(definition.required_scope)
        except PermissionError:
            return PolicyDecision(False, False, "required_scope_missing")
        needs_approval = definition.approval_required or definition.risk in {"write", "sensitive"}
        return PolicyDecision(True, needs_approval, "approval_required" if needs_approval else "allowed")
