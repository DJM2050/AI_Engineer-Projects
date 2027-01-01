"""Bounded action lifecycle with tenant- and payload-bound one-time approvals.

This in-memory reference implementation is for local demos and tests. It is not a
durable approval service and must not be used as a production authorization store.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

from .policy import ExecutionBudget, ToolPolicy


class PrincipalContext(Protocol):
    subject: str
    tenant_id: str

    def require(self, scope: str) -> None: ...


@dataclass(frozen=True)
class ActionPlan:
    action_id: str
    tenant_id: str
    requested_by: str
    tool_name: str
    payload: dict[str, Any]
    payload_digest: str
    idempotency_key: str
    approval_id: str
    expires_at: datetime


@dataclass(frozen=True)
class ActionReceipt:
    action_id: str
    tool_name: str
    payload_digest: str
    result: Any


@dataclass
class _Approval:
    plan: ActionPlan
    status: str = "pending"
    approved_by: str | None = None
    consumed: bool = False


def _canonical_payload(payload: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    normalized = json.loads(json.dumps(payload, sort_keys=True, separators=(",", ":")))
    encoded = json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return normalized, hashlib.sha256(encoded).hexdigest()


class ActionRuntime:
    """Policy-enforced action proposal and one-time approval coordinator."""

    def __init__(
        self,
        policy: ToolPolicy,
        *,
        approval_ttl: timedelta = timedelta(minutes=15),
    ) -> None:
        if approval_ttl.total_seconds() <= 0:
            raise ValueError("approval_ttl_must_be_positive")
        self._policy = policy
        self._approval_ttl = approval_ttl
        self._approvals: dict[str, _Approval] = {}

    def prepare(
        self,
        principal: PrincipalContext,
        *,
        tool_name: str,
        payload: Mapping[str, Any],
        idempotency_key: str,
        budget: ExecutionBudget,
        estimated_tokens: int,
        action_id: str | None = None,
        approval_id: str | None = None,
        track_in_memory: bool = True,
        now: datetime | None = None,
    ) -> ActionPlan:
        if not idempotency_key.strip():
            raise ValueError("idempotency_key_required")
        decision = self._policy.evaluate(principal, tool_name, budget, estimated_tokens)
        if not decision.allowed:
            raise PermissionError(decision.reason)
        if not decision.requires_human_approval:
            raise ValueError("action_runtime_requires_approval_gated_tool")
        normalized, digest = _canonical_payload(payload)
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None:
            raise ValueError("timezone_aware_time_required")
        plan = ActionPlan(
            action_id=action_id or str(uuid4()),
            tenant_id=principal.tenant_id,
            requested_by=principal.subject,
            tool_name=tool_name,
            payload=normalized,
            payload_digest=digest,
            idempotency_key=idempotency_key,
            approval_id=approval_id or str(uuid4()),
            expires_at=timestamp + self._approval_ttl,
        )
        if track_in_memory:
            self._approvals[plan.approval_id] = _Approval(plan=plan)
        return plan

    def approve(
        self,
        approver: PrincipalContext,
        *,
        approval_id: str,
        payload: Mapping[str, Any],
        now: datetime | None = None,
    ) -> ActionPlan:
        approver.require("actions:approve")
        approval = self._approvals.get(approval_id)
        if approval is None:
            raise ValueError("approval_not_found")
        plan = approval.plan
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None:
            raise ValueError("timezone_aware_time_required")
        if timestamp >= plan.expires_at:
            approval.status = "expired"
            raise PermissionError("approval_expired")
        if approver.tenant_id != plan.tenant_id:
            raise PermissionError("approval_tenant_mismatch")
        if approver.subject == plan.requested_by:
            raise PermissionError("self_approval_not_permitted")
        _, digest = _canonical_payload(payload)
        if digest != plan.payload_digest:
            raise PermissionError("approval_payload_mismatch")
        if approval.status != "pending" or approval.consumed:
            raise ValueError("approval_not_pending")
        approval.status = "approved"
        approval.approved_by = approver.subject
        return plan

    def execute(
        self,
        executor: Callable[[dict[str, Any], str], Any],
        *,
        approval_id: str,
        principal: PrincipalContext,
        payload: Mapping[str, Any],
        now: datetime | None = None,
    ) -> ActionReceipt:
        approval = self._approvals.get(approval_id)
        if approval is None:
            raise ValueError("approval_not_found")
        plan = approval.plan
        timestamp = now or datetime.now(UTC)
        if timestamp.tzinfo is None:
            raise ValueError("timezone_aware_time_required")
        if timestamp >= plan.expires_at:
            approval.status = "expired"
            raise PermissionError("approval_expired")
        if principal.tenant_id != plan.tenant_id:
            raise PermissionError("execution_tenant_mismatch")
        if approval.status != "approved" or approval.consumed:
            raise PermissionError("approval_not_approved_or_already_consumed")
        _, digest = _canonical_payload(payload)
        if digest != plan.payload_digest:
            raise PermissionError("execution_payload_mismatch")
        principal.require("actions:execute")
        self._policy.require_tool_scope(principal, plan.tool_name)
        # Consume before crossing the adapter boundary: this prevents a replay from
        # creating a duplicate side effect. Failed calls require reconciliation.
        approval.consumed = True
        approval.status = "consumed"
        result = executor(dict(plan.payload), plan.idempotency_key)
        return ActionReceipt(plan.action_id, plan.tool_name, plan.payload_digest, result)
