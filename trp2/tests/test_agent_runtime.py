from datetime import UTC, datetime, timedelta

import pytest

from clientops.agent_runtime import ActionRuntime
from clientops.identity import AuthenticatedPrincipal
from clientops.policy import ExecutionBudget, ToolDefinition, ToolPolicy


def principal(subject="user-1", tenant="11111111-1111-4111-8111-111111111111", scopes=None):
    return AuthenticatedPrincipal(
        subject=subject,
        tenant_id=tenant,
        scopes=frozenset(scopes or {"crm:write", "actions:approve", "actions:execute"}),
    )


def runtime():
    policy = ToolPolicy((ToolDefinition("crm.account.upsert", "crm:write", "write"),))
    return ActionRuntime(policy, approval_ttl=timedelta(minutes=10))


def prepare(rt, actor=None, payload=None, now=None):
    return rt.prepare(
        actor or principal(),
        tool_name="crm.account.upsert",
        payload=payload or {"account_ref": "SYNTH-1001", "tier": "enterprise"},
        idempotency_key="case-001-action-001",
        budget=ExecutionBudget(5, 4000),
        estimated_tokens=250,
        now=now,
    )


def test_action_requires_approval_and_executes_once():
    rt = runtime()
    now = datetime(2027, 1, 1, tzinfo=UTC)
    plan = prepare(rt, now=now)
    called = []
    rt.approve(principal("approver"), approval_id=plan.approval_id, payload=plan.payload, now=now)
    receipt = rt.execute(
        lambda payload, key: called.append((payload, key)) or {"external_id": "CRM-1"},
        approval_id=plan.approval_id, principal=principal(), payload=plan.payload, now=now,
    )
    assert receipt.action_id == plan.action_id
    assert len(called) == 1
    with pytest.raises(PermissionError, match="already_consumed"):
        rt.execute(
            lambda *_: called.append("duplicate"),
            approval_id=plan.approval_id, principal=principal(), payload=plan.payload, now=now,
        )
    assert len(called) == 1


def test_changed_payload_cannot_be_approved_or_executed():
    rt = runtime()
    now = datetime(2027, 1, 1, tzinfo=UTC)
    plan = prepare(rt, now=now)
    with pytest.raises(PermissionError, match="payload_mismatch"):
        rt.approve(
            principal("approver"), approval_id=plan.approval_id,
            payload={"account_ref": "SYNTH-1001", "tier": "standard"}, now=now,
        )


def test_cross_tenant_approval_and_execution_are_denied():
    rt = runtime()
    now = datetime(2027, 1, 1, tzinfo=UTC)
    plan = prepare(rt, now=now)
    other_tenant = principal(
        "attacker", "22222222-2222-4222-8222-222222222222",
    )
    with pytest.raises(PermissionError, match="tenant_mismatch"):
        rt.approve(other_tenant, approval_id=plan.approval_id, payload=plan.payload, now=now)


def test_expired_approval_cannot_be_approved():
    rt = runtime()
    now = datetime(2027, 1, 1, tzinfo=UTC)
    plan = prepare(rt, now=now)
    with pytest.raises(PermissionError, match="approval_expired"):
        rt.approve(
            principal("approver"), approval_id=plan.approval_id,
            payload=plan.payload, now=now + timedelta(minutes=10),
        )


def test_missing_execution_scope_is_denied():
    rt = runtime()
    now = datetime(2027, 1, 1, tzinfo=UTC)
    plan = prepare(rt, now=now)
    rt.approve(principal("approver"), approval_id=plan.approval_id, payload=plan.payload, now=now)
    executor_calls = []
    no_execute = principal(scopes={"actions:approve"})
    with pytest.raises(PermissionError, match="required_scope_missing"):
        rt.execute(
            lambda *_: executor_calls.append(True),
            approval_id=plan.approval_id, principal=no_execute, payload=plan.payload, now=now,
        )
    assert executor_calls == []


def test_policy_denies_missing_tool_scope_before_proposal():
    rt = runtime()
    now = datetime(2027, 1, 1, tzinfo=UTC)
    with pytest.raises(PermissionError, match="required_scope_missing"):
        prepare(rt, actor=principal(scopes={"actions:approve", "actions:execute"}), now=now)


def test_requester_cannot_approve_own_action():
    rt = runtime()
    now = datetime(2027, 1, 1, tzinfo=UTC)
    requester = principal("same-user")
    plan = prepare(rt, actor=requester, now=now)
    with pytest.raises(PermissionError, match="self_approval_not_permitted"):
        rt.approve(requester, approval_id=plan.approval_id, payload=plan.payload, now=now)


def test_execution_rechecks_tool_specific_scope():
    rt = runtime()
    now = datetime(2027, 1, 1, tzinfo=UTC)
    plan = prepare(rt, now=now)
    rt.approve(principal("approver"), approval_id=plan.approval_id, payload=plan.payload, now=now)
    actor_without_crm_scope = principal(scopes={"actions:execute"})
    calls = []
    with pytest.raises(PermissionError, match="required_scope_missing"):
        rt.execute(
            lambda *_: calls.append(True), approval_id=plan.approval_id,
            principal=actor_without_crm_scope, payload=plan.payload, now=now,
        )
    assert calls == []
