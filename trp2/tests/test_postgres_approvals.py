from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from clientops.agent_runtime import ActionPlan
from clientops.identity import AuthenticatedPrincipal
from clientops.policy import ToolDefinition, ToolPolicy
from clientops.postgres_approvals import PostgresApprovalStore, _payload_digest


def principal(scopes=frozenset({"crm:write", "actions:execute", "actions:approve"})):
    return AuthenticatedPrincipal(
        subject="user-1",
        tenant_id="11111111-1111-4111-8111-111111111111",
        scopes=scopes,
    )


def policy():
    return ToolPolicy((ToolDefinition("crm.account.upsert", "crm:write", "write"),))


def test_payload_digest_is_key_order_independent():
    assert _payload_digest({"a": 1, "b": 2}) == _payload_digest({"b": 2, "a": 1})


def test_store_requires_connection_string_and_destination_allowlist():
    with pytest.raises(ValueError, match="connection_string"):
        PostgresApprovalStore("", policy())
    with pytest.raises(ValueError, match="destination_allowlist"):
        PostgresApprovalStore("postgresql://local", policy(), allowed_destinations=frozenset())


def test_plan_must_match_authenticated_principal_before_database_access():
    store = PostgresApprovalStore("postgresql://local", policy())
    now = datetime.now(UTC)
    payload = {"account_ref": "SYNTH-1"}
    plan = ActionPlan(
        action_id=str(uuid4()), tenant_id=principal().tenant_id,
        requested_by="different-user", tool_name="crm.account.upsert",
        payload=payload, payload_digest=_payload_digest(payload),
        idempotency_key="case-1-write-1", approval_id=str(uuid4()),
        expires_at=now + timedelta(minutes=10),
    )
    with pytest.raises(PermissionError, match="principal_mismatch"):
        store.persist_plan(principal(), plan)


def test_outbox_destination_is_allowlisted_before_database_access():
    store = PostgresApprovalStore("postgresql://local", policy())
    with pytest.raises(PermissionError, match="destination_not_allowlisted"):
        store.consume_to_outbox(
            principal(), approval_id=str(uuid4()), destination="arbitrary-host",
        )
