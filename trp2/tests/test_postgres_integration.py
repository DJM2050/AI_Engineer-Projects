import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from clientops.agent_runtime import ActionRuntime
from clientops.budgeted_model_gateway import BudgetedModelGateway
from clientops.connectors import MockCRM, MockSupport
from clientops.domain import EventType, new_event
from clientops.identity import AuthenticatedPrincipal
from clientops.model_gateway import (
    DataClassification,
    ModelGateway,
    ModelRequest,
    ModelResponse,
    ModelRoute,
    ModelUsage,
)
from clientops.oidc import OIDCAuthenticator, OIDCSettings, PostgresMembershipResolver
from clientops.outbox_dispatcher import OutboxDispatcher
from clientops.policy import ExecutionBudget, ToolDefinition, ToolPolicy
from clientops.postgres_api import create_postgres_app
from clientops.postgres_approvals import PostgresApprovalStore
from clientops.postgres_model_budget import PostgresModelBudgetStore
from clientops.postgres_outbox import PostgresOutboxWorker
from clientops.postgres_projection import PostgresCaseProjector
from clientops.postgres_store import PostgresEventStore

psycopg = pytest.importorskip("psycopg")

ADMIN_DSN = os.getenv("CLIENTOPS_TEST_POSTGRES_ADMIN_DSN")
RUNTIME_DSN = os.getenv("CLIENTOPS_TEST_POSTGRES_RUNTIME_DSN")
pytestmark = pytest.mark.skipif(
    not ADMIN_DSN or not RUNTIME_DSN,
    reason="PostgreSQL integration DSNs are not configured",
)


@pytest.fixture(scope="module")
def tenants():
    tenant_a = str(uuid4())
    tenant_b = str(uuid4())
    suffix = uuid4().hex[:12]
    runtime_role = "clientops_runtime"
    password = "clientops-test-password"

    with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
        root = Path(__file__).parents[1]
        admin.execute(
            (root / "migrations/postgresql/001_tenant_event_store.sql").read_text(),
            prepare=False,
        )
        admin.execute(
            (root / "migrations/postgresql/002_action_approvals.sql").read_text(),
            prepare=False,
        )
        admin.execute(
            (root / "migrations/postgresql/003_model_cost_governance.sql").read_text(),
            prepare=False,
        )
        admin.execute(
            (root / "migrations/postgresql/004_outbox_external_receipt.sql").read_text(),
            prepare=False,
        )
        admin.execute(
            (root / "migrations/postgresql/005_model_budget_inflight.sql").read_text(),
            prepare=False,
        )
        admin.execute(
            f"""DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{runtime_role}') THEN
                    CREATE ROLE {runtime_role} LOGIN PASSWORD '{password}'
                      NOSUPERUSER NOBYPASSRLS;
                END IF;
            END $$;"""
        )
        admin.execute(
            f"ALTER ROLE {runtime_role} WITH LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS"
        )
        admin.execute(
            f"GRANT USAGE ON SCHEMA public TO {runtime_role}"
        )
        admin.execute(
            f"GRANT SELECT, INSERT, UPDATE ON action_approvals, action_execution_outbox "
            f"TO {runtime_role}"
        )
        admin.execute(f"GRANT SELECT, INSERT ON case_events TO {runtime_role}")
        admin.execute(f"GRANT SELECT ON tenant_memberships TO {runtime_role}")
        admin.execute(f"GRANT SELECT, INSERT, UPDATE ON case_projection TO {runtime_role}")
        admin.execute(
            f"GRANT SELECT, INSERT, UPDATE ON tenant_model_budget_periods, "
            f"model_budget_reservations, model_usage_events TO {runtime_role}"
        )
        admin.execute(
            "INSERT INTO tenants (tenant_id, tenant_key, display_name) VALUES (%s, %s, %s), (%s, %s, %s)",
            (
                tenant_a, f"ci-a-{suffix}", "CI Tenant A",
                tenant_b, f"ci-b-{suffix}", "CI Tenant B",
            ),
        )
        admin.execute(
            "INSERT INTO tenant_memberships (tenant_id, subject_id, role) VALUES (%s, %s, %s), (%s, %s, %s)",
            (tenant_a, "requester", "member", tenant_a, "approver", "admin"),
        )
    return tenant_a, tenant_b


def principal(tenant_id, subject, scopes):
    return AuthenticatedPrincipal(
        subject=subject,
        tenant_id=tenant_id,
        scopes=frozenset(scopes),
    )


def test_postgres_approval_outbox_lifecycle_and_rls(tenants):
    tenant_a, tenant_b = tenants
    policy = ToolPolicy((
        ToolDefinition("crm.account.upsert", "crm:write", "write"),
        ToolDefinition("support.ticket.create", "support:write", "write"),
    ))
    runtime = ActionRuntime(policy)
    requester = principal(
        tenant_a, "requester",
        {"crm:write", "support:write", "actions:execute", "outbox:lease", "outbox:deliver"},
    )
    approver = principal(tenant_a, "approver", {"actions:approve"})

    with psycopg.connect(RUNTIME_DSN) as conn:
        # RLS fails closed when tenant context is not established.
        assert conn.execute("SELECT count(*) FROM action_approvals").fetchone()[0] == 0

    plan = runtime.prepare(
        requester,
        tool_name="crm.account.upsert",
        payload={"account_ref": "SYNTH-1001", "status": "ready"},
        idempotency_key=f"ci-{uuid4()}",
        budget=ExecutionBudget(4, 3000),
        estimated_tokens=100,
    )
    store = PostgresApprovalStore(RUNTIME_DSN, policy)
    approval_id = store.persist_plan(requester, plan)
    assert approval_id == plan.approval_id
    other_tenant_approver = principal(tenant_b, "other-approver", {"actions:approve"})
    with pytest.raises(PermissionError, match="not_approvable"):
        store.approve(other_tenant_approver, approval_id=approval_id, payload=plan.payload)
    assert store.approve(approver, approval_id=approval_id, payload=plan.payload) == approval_id
    outbox_id = store.consume_to_outbox(
        requester, approval_id=approval_id, destination="crm",
    )

    worker = PostgresOutboxWorker(RUNTIME_DSN)
    leased = worker.lease_batch(requester, worker_id="ci-worker-a", batch_size=5)
    command = next(item for item in leased if item.outbox_id == outbox_id)
    assert command.command["payload"] == plan.payload
    assert command.command["idempotency_key"] == plan.idempotency_key
    assert not worker.mark_delivered(
        requester, worker_id="wrong-worker", outbox_id=outbox_id,
    )
    receipt = {"external_id": "SYNTH-1001", "created": True, "system": "mock_crm"}
    assert worker.mark_delivered(
        requester, worker_id="ci-worker-a", outbox_id=outbox_id, receipt=receipt,
    )
    with psycopg.connect(RUNTIME_DSN) as conn:
        conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant_a))
        stored_receipt = conn.execute(
            "SELECT external_receipt FROM action_execution_outbox WHERE outbox_id=%s",
            (outbox_id,),
        ).fetchone()[0]
    assert stored_receipt == receipt

    other_tenant_worker = principal(tenant_b, "other-worker", {"outbox:lease"})
    assert worker.lease_batch(other_tenant_worker, worker_id="ci-worker-b") == []

    second_plan = runtime.prepare(
        requester,
        tool_name="crm.account.upsert",
        payload={"account_ref": "SYNTH-1002", "status": "ready"},
        idempotency_key=f"ci-{uuid4()}",
        budget=ExecutionBudget(4, 3000),
        estimated_tokens=100,
    )
    second_id = store.persist_plan(requester, second_plan)
    store.approve(approver, approval_id=second_id, payload=second_plan.payload)
    second_outbox_id = store.consume_to_outbox(
        requester, approval_id=second_id, destination="crm",
    )
    second_lease = worker.lease_batch(requester, worker_id="ci-worker-c", batch_size=5)
    assert any(item.outbox_id == second_outbox_id for item in second_lease)
    assert worker.mark_failed(
        requester, worker_id="ci-worker-c", outbox_id=second_outbox_id,
        error="synthetic downstream failure", max_attempts=1,
    ) == "dead_letter"

    third_plan = runtime.prepare(
        requester,
        tool_name="crm.account.upsert",
        payload={"account_ref": "SYNTH-1003", "status": "ready"},
        idempotency_key=f"ci-{uuid4()}",
        budget=ExecutionBudget(4, 3000),
        estimated_tokens=100,
    )
    third_id = store.persist_plan(requester, third_plan)
    store.approve(approver, approval_id=third_id, payload=third_plan.payload)
    third_outbox_id = store.consume_to_outbox(
        requester, approval_id=third_id, destination="crm",
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(worker.lease_batch, requester, worker_id="parallel-a", batch_size=5),
            pool.submit(worker.lease_batch, requester, worker_id="parallel-b", batch_size=5),
        ]
        batches = [future.result() for future in futures]
    leased = [item for batch in batches for item in batch if item.outbox_id == third_outbox_id]
    assert len(leased) == 1
    owner = "parallel-a" if any(item.outbox_id == third_outbox_id for item in batches[0]) else "parallel-b"
    assert worker.mark_delivered(requester, worker_id=owner, outbox_id=third_outbox_id)

    fourth_plan = runtime.prepare(
        requester,
        tool_name="crm.account.upsert",
        payload={"account_ref": "SYNTH-1004", "status": "ready"},
        idempotency_key=f"ci-{uuid4()}",
        budget=ExecutionBudget(4, 3000),
        estimated_tokens=100,
    )
    fourth_id = store.persist_plan(requester, fourth_plan)
    store.approve(approver, approval_id=fourth_id, payload=fourth_plan.payload)
    fourth_outbox_id = store.consume_to_outbox(
        requester, approval_id=fourth_id, destination="crm",
    )
    assert any(
        item.outbox_id == fourth_outbox_id
        for item in worker.lease_batch(
            requester, worker_id="crashed-worker", max_attempts=1,
        )
    )
    with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
        admin.execute(
            "UPDATE action_execution_outbox SET lease_expires_at=now() - interval '1 second' "
            "WHERE outbox_id=%s", (fourth_outbox_id,),
        )
    assert worker.lease_batch(
        requester, worker_id="recovery-worker", max_attempts=1,
    ) == []
    with psycopg.connect(RUNTIME_DSN) as conn:
        conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant_a))
        status = conn.execute(
            "SELECT status FROM action_execution_outbox WHERE outbox_id=%s",
            (fourth_outbox_id,),
        ).fetchone()[0]
    assert status == "dead_letter"

    with pytest.raises(PermissionError, match="not_approved_expired_or_consumed"):
        store.consume_to_outbox(requester, approval_id=approval_id, destination="crm")


def test_postgres_tenant_model_budget_reserve_settle_release_and_expiry(tenants):
    tenant_a, tenant_b = tenants
    requester = principal(tenant_a, "model-user", {"model:invoke"})
    budget_admin = principal(tenant_a, "budget-admin", {"model:budget:manage"})
    period = date(2027, 1, 1)
    store = PostgresModelBudgetStore(RUNTIME_DSN)
    store.configure_budget(
        budget_admin, period_start=period,
        budget_limit_usd=Decimal("0.01000000"),
    )
    trace = f"budget-{uuid4()}"

    reservation_id = store.reserve(
        requester, trace_id=trace, period_start=period,
        estimated_cost_usd=Decimal("0.00600000"),
    )
    assert store.reserve(
        requester, trace_id=trace, period_start=period,
        estimated_cost_usd=Decimal("0.00600000"),
    ) == reservation_id
    with pytest.raises(PermissionError, match="trace_id_in_progress"):
        store.reserve(
            requester, trace_id=trace, period_start=period,
            estimated_cost_usd=Decimal("0.00600000"),
            allow_existing_pending=False,
        )

    with pytest.raises(PermissionError, match="tenant_model_budget_exceeded"):
        store.reserve(
            requester, trace_id=f"over-{uuid4()}", period_start=period,
            estimated_cost_usd=Decimal("0.00500000"),
        )

    store.mark_inference_started(requester, reservation_id=reservation_id)

    usage = ModelUsage(
        model_name="synthetic-model",
        provider_name="mock",
        trace_id=trace,
        input_tokens=100,
        output_tokens=40,
        cost_usd=0.004,
        budget_exceeded=False,
    )
    usage_id = store.settle(
        requester, reservation_id=reservation_id, usage=usage,
        classification=DataClassification.INTERNAL,
    )
    assert usage_id
    with pytest.raises(ValueError, match="budget_limit_below_committed_and_reserved"):
        store.configure_budget(
            budget_admin, period_start=period,
            budget_limit_usd=Decimal("0.00300000"),
        )
    with pytest.raises(PermissionError, match="reservation_not_pending"):
        store.settle(
            requester, reservation_id=reservation_id, usage=usage,
            classification=DataClassification.INTERNAL,
        )

    release_trace = f"release-{uuid4()}"
    release_id = store.reserve(
        requester, trace_id=release_trace, period_start=period,
        estimated_cost_usd=Decimal("0.00300000"),
    )
    assert store.release(requester, reservation_id=release_id) is True
    assert store.release(requester, reservation_id=release_id) is False

    expiry_trace = f"expire-{uuid4()}"
    expiry_id = store.reserve(
        requester, trace_id=expiry_trace, period_start=period,
        estimated_cost_usd=Decimal("0.00200000"),
        ttl=timedelta(minutes=1),
    )
    with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
        admin.execute(
            "UPDATE model_budget_reservations SET expires_at=now() - interval '1 second' "
            "WHERE reservation_id=%s", (expiry_id,),
        )
    assert store.expire_stale(budget_admin, period_start=period) == Decimal("0.00200000")

    uncertain_id = store.reserve(
        requester, trace_id=f"uncertain-{uuid4()}", period_start=period,
        estimated_cost_usd=Decimal("0.00200000"),
        ttl=timedelta(minutes=1),
    )
    store.mark_inference_started(requester, reservation_id=uncertain_id)
    with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
        admin.execute(
            "UPDATE model_budget_reservations SET expires_at=now() - interval '1 second' "
            "WHERE reservation_id=%s", (uncertain_id,),
        )
    assert store.expire_stale(budget_admin, period_start=period) == Decimal("0")
    with pytest.raises(PermissionError, match="requires_reconciliation"):
        store.release(requester, reservation_id=uncertain_id)
    assert store.reconcile_pending(
        budget_admin, reservation_id=uncertain_id,
    ) == "released"

    with pytest.raises(ValueError, match="trace_id_already_used"):
        store.reserve(
            requester, trace_id=expiry_trace, period_start=period,
            estimated_cost_usd=Decimal("0.00200000"),
        )

    other_tenant = principal(tenant_b, "model-user-b", {"model:invoke"})
    with pytest.raises(PermissionError, match="tenant_model_budget_not_configured"):
        store.reserve(
            other_tenant, trace_id=f"unconfigured-{uuid4()}",
            period_start=date(2027, 3, 1),
            estimated_cost_usd=Decimal("0.00100000"),
        )
    with pytest.raises(ValueError, match="reservation_not_found"):
        store.settle(
            other_tenant, reservation_id=reservation_id, usage=usage,
            classification=DataClassification.INTERNAL,
        )

    with psycopg.connect(RUNTIME_DSN) as conn:
        conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant_a))
        budget = conn.execute(
            """SELECT committed_cost_usd, reserved_cost_usd
               FROM tenant_model_budget_periods
               WHERE tenant_id=%s AND period_start=%s""",
            (tenant_a, period),
        ).fetchone()
        assert budget == (Decimal("0.00400000"), Decimal("0E-8"))
        with pytest.raises(psycopg.Error), conn.transaction():
            conn.execute(
                "UPDATE model_usage_events SET cost_usd=0 WHERE usage_id=%s",
                (usage_id,),
            )



def test_postgres_monthly_budget_serializes_concurrent_reservations(tenants):
    tenant_a, _ = tenants
    actor = principal(tenant_a, "parallel-budget-user", {"model:invoke"})
    budget_admin = principal(tenant_a, "budget-admin", {"model:budget:manage"})
    store = PostgresModelBudgetStore(RUNTIME_DSN)
    period = date(2027, 2, 1)
    store.configure_budget(
        budget_admin, period_start=period,
        budget_limit_usd=Decimal("0.01000000"),
    )

    def reserve(trace_id):
        try:
            return store.reserve(
                actor, trace_id=trace_id, period_start=period,
                estimated_cost_usd=Decimal("0.00700000"),
            )
        except PermissionError:
            return "denied"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(reserve, f"parallel-budget-{uuid4()}"),
            pool.submit(reserve, f"parallel-budget-{uuid4()}"),
        ]
        results = [future.result() for future in futures]
    assert results.count("denied") == 1
    assert sum(result != "denied" for result in results) == 1

    with psycopg.connect(RUNTIME_DSN) as conn:
        conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant_a))
        reserved = conn.execute(
            """SELECT reserved_cost_usd FROM tenant_model_budget_periods
               WHERE tenant_id=%s AND period_start=%s""",
            (tenant_a, period),
        ).fetchone()[0]
    assert reserved == Decimal("0.00700000")



def test_postgres_outbox_dispatcher_executes_approved_command_and_persists_receipt(tenants):
    tenant_a, _ = tenants
    policy = ToolPolicy((
        ToolDefinition("crm.account.upsert", "crm:write", "write"),
        ToolDefinition("support.ticket.create", "support:write", "write"),
    ))
    runtime = ActionRuntime(policy)
    requester = principal(
        tenant_a, "requester",
        {"crm:write", "support:write", "actions:execute", "outbox:lease", "outbox:deliver"},
    )
    approver = principal(tenant_a, "approver", {"actions:approve"})
    plan = runtime.prepare(
        requester,
        tool_name="crm.account.upsert",
        payload={"account_ref": "SYNTH-DISPATCH-1", "fields": {"lifecycle": "onboarding"}},
        idempotency_key=f"dispatch-{uuid4()}",
        budget=ExecutionBudget(4, 3000),
        estimated_tokens=100,
    )
    approvals = PostgresApprovalStore(RUNTIME_DSN, policy)
    approvals.persist_plan(requester, plan)
    approvals.approve(approver, approval_id=plan.approval_id, payload=plan.payload)
    outbox_id = approvals.consume_to_outbox(
        requester, approval_id=plan.approval_id, destination="crm",
    )

    crm = MockCRM()
    worker = PostgresOutboxWorker(RUNTIME_DSN)
    dispatcher = OutboxDispatcher(crm=crm)
    result = dispatcher.dispatch_batch(
        worker, requester, worker_id="integrated-dispatcher",
    )

    assert result.delivered == 1
    assert result.retried == result.dead_lettered == result.lease_lost == 0
    assert crm.accounts["SYNTH-DISPATCH-1"] == {"lifecycle": "onboarding"}
    with psycopg.connect(RUNTIME_DSN) as conn:
        conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant_a))
        row = conn.execute(
            """SELECT status, external_receipt FROM action_execution_outbox
               WHERE tenant_id=%s AND outbox_id=%s""",
            (tenant_a, outbox_id),
        ).fetchone()
    assert row[0] == "delivered"
    assert row[1]["system"] == "mock_crm"
    assert row[1]["external_id"] == "SYNTH-DISPATCH-1"


    support_plan = runtime.prepare(
        requester,
        tool_name="support.ticket.create",
        payload={
            "case_ref": "CASE-SUPPORT-1",
            "summary": "Synthetic onboarding ticket",
            "priority": "high",
        },
        idempotency_key=f"support-dispatch-{uuid4()}",
        budget=ExecutionBudget(4, 3000),
        estimated_tokens=100,
    )
    approvals.persist_plan(requester, support_plan)
    approvals.approve(
        approver, approval_id=support_plan.approval_id, payload=support_plan.payload,
    )
    support_outbox_id = approvals.consume_to_outbox(
        requester, approval_id=support_plan.approval_id, destination="support",
    )

    # A CRM-only worker must leave support work pending for its own adapter.
    crm_only = OutboxDispatcher(crm=MockCRM()).dispatch_batch(
        worker, requester, worker_id="crm-only-worker",
    )
    assert crm_only.leased == 0
    support = MockSupport()
    support_result = OutboxDispatcher(support=support).dispatch_batch(
        worker, requester, worker_id="support-worker",
    )
    assert support_result.delivered == 1
    assert support.tickets["MOCK-00001"]["priority"] == "high"
    with psycopg.connect(RUNTIME_DSN) as conn:
        conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant_a))
        support_row = conn.execute(
            """SELECT status, external_receipt FROM action_execution_outbox
               WHERE tenant_id=%s AND outbox_id=%s""",
            (tenant_a, support_outbox_id),
        ).fetchone()
    assert support_row[0] == "delivered"
    assert support_row[1]["system"] == "mock_support"



def test_postgres_case_projection_rebuilds_from_events_and_is_tenant_scoped(tenants):
    tenant_a, tenant_b = tenants
    writer = principal(tenant_a, "requester", {"cases:project", "cases:read"})
    reader_other_tenant = principal(tenant_b, "tenant-b-reader", {"cases:read"})
    events = PostgresEventStore(RUNTIME_DSN)
    projector = PostgresCaseProjector(RUNTIME_DSN)
    case_id = f"CASE-PROJECTION-{uuid4()}"

    created = new_event(
        case_id, EventType.CASE_CREATED,
        {
            "customer_ref": "SYNTH-PROJ-1001",
            "request_type": "onboarding",
            "summary": "Synthetic enterprise onboarding",
        },
        f"projection-created-{uuid4()}",
    )
    assert events.append(tenant_a, writer.subject, created)
    first = projector.project_case(writer, case_id=case_id)
    assert first.status == "open"
    assert first.replayed_events == 1

    extraction_events = [
        new_event(
            case_id, EventType.EXTRACTION_COMPLETED, {"extractor": "synthetic"},
            f"projection-extraction-{uuid4()}",
        )
        for _ in range(2)
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        appended = list(pool.map(
            lambda event: events.append(tenant_a, writer.subject, event),
            extraction_events,
        ))
    assert appended == [True, True]
    second = projector.project_case(writer, case_id=case_id)
    assert second.status == "extracted"
    assert second.replayed_events == 2
    assert second.last_event_sequence > first.last_event_sequence

    proposed = new_event(
        case_id, EventType.ACTION_PROPOSED,
        {"tool_name": "crm.account.upsert", "payload": {"account_ref": "SYNTH-PROJ-1001"}},
        f"projection-proposed-{uuid4()}",
    )
    assert events.append(tenant_a, writer.subject, proposed)
    third = projector.project_case(writer, case_id=case_id)
    assert third.status == "awaiting_approval"
    assert third.replayed_events == 1

    repeated = projector.project_case(writer, case_id=case_id)
    assert repeated.last_event_sequence == third.last_event_sequence
    assert repeated.replayed_events == 0
    projected = projector.get_projection(writer, case_id=case_id)
    assert projected["status"] == "awaiting_approval"
    assert projected["customer_ref"] == "SYNTH-PROJ-1001"
    assert projected["proposed_action"]["tool_name"] == "crm.account.upsert"
    assert projector.get_projection(reader_other_tenant, case_id=case_id) is None



def test_postgres_membership_resolver_enforces_subject_and_tenant_scope(tenants):
    tenant_a, tenant_b = tenants
    resolver = PostgresMembershipResolver(RUNTIME_DSN)
    resolver.require_membership("requester", tenant_a)
    resolver.require_membership("approver", tenant_a)
    with pytest.raises(PermissionError, match="active_tenant_membership_required"):
        resolver.require_membership("requester", tenant_b)
    with pytest.raises(PermissionError, match="active_tenant_membership_required"):
        resolver.require_membership("unknown-subject", tenant_a)



class StaticSigningKey:
    def __init__(self, key):
        self.key = key


class StaticSigningKeyResolver:
    def __init__(self, key):
        self.key = key

    def get_signing_key_from_jwt(self, token):
        return StaticSigningKey(self.key)


def test_protected_postgres_api_uses_oidc_membership_and_tenant_rls(tenants):
    tenant_a, tenant_b = tenants
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": "https://identity.integration.test/",
            "aud": "clientops-api",
            "sub": "requester",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "scope": "cases:write cases:read",
        },
        private_key,
        algorithm="RS256",
    )
    authenticator = OIDCAuthenticator(
        OIDCSettings(
            "https://identity.integration.test/",
            "clientops-api",
            "https://identity.integration.test/.well-known/jwks.json",
        ),
        PostgresMembershipResolver(RUNTIME_DSN),
        signing_key_resolver=StaticSigningKeyResolver(private_key.public_key()),
    )
    client = TestClient(create_postgres_app(
        authenticator, PostgresEventStore(RUNTIME_DSN),
    ))
    idempotency_key = f"api-integration-{uuid4()}"
    request_headers = {
        "Authorization": f"Bearer {token}",
        "X-Tenant-ID": tenant_a,
        "Idempotency-Key": idempotency_key,
    }
    response = client.post(
        "/cases",
        headers=request_headers,
        json={
            "customer_ref": "SYNTH-API-1001",
            "request_type": "onboarding",
            "summary": "Authenticated PostgreSQL API integration case",
        },
    )
    assert response.status_code == 201, response.text
    case_id = response.json()["case_id"]
    assert response.json()["case"]["status"] == "open"

    read = client.get(
        f"/cases/{case_id}/events",
        headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_a},
    )
    assert read.status_code == 200, read.text
    assert read.json()["case"]["customer_ref"] == "SYNTH-API-1001"
    assert len(read.json()["events"]) == 1

    cross_tenant = client.get(
        f"/cases/{case_id}/events",
        headers={"Authorization": f"Bearer {token}", "X-Tenant-ID": tenant_b},
    )
    assert cross_tenant.status_code == 403



def test_protected_postgres_api_runs_durable_action_approval_and_outbox_flow(tenants):
    tenant_a, tenant_b = tenants
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(UTC)

    def issue(subject, scopes):
        return jwt.encode(
            {
                "iss": "https://identity.actions.test/",
                "aud": "clientops-api",
                "sub": subject,
                "iat": now,
                "exp": now + timedelta(minutes=5),
                "scope": " ".join(scopes),
            },
            private_key,
            algorithm="RS256",
        )

    requester_token = issue(
        "requester",
        {"cases:write", "cases:read", "actions:propose", "actions:read",
         "actions:execute", "crm:write"},
    )
    approver_token = issue("approver", {"actions:approve", "actions:read"})
    self_approver_token = issue("requester", {"actions:approve", "actions:read"})
    authenticator = OIDCAuthenticator(
        OIDCSettings(
            "https://identity.actions.test/",
            "clientops-api",
            "https://identity.actions.test/.well-known/jwks.json",
        ),
        PostgresMembershipResolver(RUNTIME_DSN),
        signing_key_resolver=StaticSigningKeyResolver(private_key.public_key()),
    )
    policy = ToolPolicy((
        ToolDefinition("crm.account.upsert", "crm:write", "write"),
    ))
    runtime = ActionRuntime(policy)
    approvals = PostgresApprovalStore(RUNTIME_DSN, policy)
    client = TestClient(create_postgres_app(
        authenticator,
        PostgresEventStore(RUNTIME_DSN),
        action_runtime=runtime,
        approval_store=approvals,
    ))

    case_response = client.post(
        "/cases",
        headers={
            "Authorization": f"Bearer {requester_token}",
            "X-Tenant-ID": tenant_a,
            "Idempotency-Key": f"case-action-{uuid4()}",
        },
        json={
            "customer_ref": "SYNTH-ACTION-1001",
            "request_type": "onboarding",
            "summary": "Case for durable action approval integration",
        },
    )
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["case_id"]

    action_headers = {
        "Authorization": f"Bearer {requester_token}",
        "X-Tenant-ID": tenant_a,
        "Idempotency-Key": f"action-propose-{uuid4()}",
    }
    action_payload = {
        "tool_name": "crm.account.upsert",
        "payload": {
            "account_ref": "SYNTH-ACTION-1001",
            "fields": {"status": "onboarding"},
        },
        "estimated_tokens": 150,
    }
    proposal = client.post(
        f"/cases/{case_id}/actions", headers=action_headers, json=action_payload,
    )
    assert proposal.status_code == 202, proposal.text
    proposal_data = proposal.json()
    replayed_proposal = client.post(
        f"/cases/{case_id}/actions", headers=action_headers, json=action_payload,
    )
    assert replayed_proposal.status_code == 202, replayed_proposal.text
    assert replayed_proposal.json()["approval_id"] == proposal_data["approval_id"]

    approval_id = proposal_data["approval_id"]
    requester_status = client.get(
        f"/approvals/{approval_id}",
        headers={"Authorization": f"Bearer {requester_token}", "X-Tenant-ID": tenant_a},
    )
    assert requester_status.status_code == 200
    assert requester_status.json()["status"] == "pending"
    assert "payload" not in requester_status.json()

    approver_headers = {
        "Authorization": f"Bearer {approver_token}",
        "X-Tenant-ID": tenant_a,
    }
    review = client.get(f"/approvals/{approval_id}", headers=approver_headers)
    assert review.status_code == 200, review.text
    approved_payload = review.json()["payload"]
    assert approved_payload["case_id"] == case_id

    self_approval = client.post(
        f"/approvals/{approval_id}/approve",
        headers={"Authorization": f"Bearer {self_approver_token}", "X-Tenant-ID": tenant_a},
        json={"payload": approved_payload},
    )
    assert self_approval.status_code == 403

    approved = client.post(
        f"/approvals/{approval_id}/approve",
        headers=approver_headers,
        json={"payload": approved_payload},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"

    consumed = client.post(
        f"/approvals/{approval_id}/consume",
        headers={
            "Authorization": f"Bearer {requester_token}",
            "X-Tenant-ID": tenant_a,
        },
        json={"destination": "crm"},
    )
    assert consumed.status_code == 202, consumed.text
    assert consumed.json()["status"] == "queued"

    final_status = client.get(
        f"/approvals/{approval_id}",
        headers={"Authorization": f"Bearer {requester_token}", "X-Tenant-ID": tenant_a},
    )
    assert final_status.status_code == 200
    assert final_status.json()["status"] == "consumed"

    cross_tenant = client.get(
        f"/approvals/{approval_id}",
        headers={"Authorization": f"Bearer {requester_token}", "X-Tenant-ID": tenant_b},
    )
    assert cross_tenant.status_code == 403



def test_postgres_approval_expiry_transitions_pending_and_approved_states(tenants):
    tenant_a, _ = tenants
    policy = ToolPolicy((
        ToolDefinition("crm.account.upsert", "crm:write", "write"),
    ))
    runtime = ActionRuntime(policy, approval_ttl=timedelta(milliseconds=250))
    requester = principal(
        tenant_a, "expiry-requester",
        {"crm:write", "actions:execute", "actions:read"},
    )
    approver = principal(tenant_a, "expiry-approver", {"actions:approve", "actions:read"})
    store = PostgresApprovalStore(RUNTIME_DSN, policy)

    def prepare(account_ref):
        return runtime.prepare(
            requester,
            tool_name="crm.account.upsert",
            payload={"account_ref": account_ref, "status": "ready"},
            idempotency_key=f"expiry-{uuid4()}",
            budget=ExecutionBudget(2, 1000),
            estimated_tokens=50,
        )

    pending_plan = prepare("SYNTH-EXPIRED-PENDING")
    pending_id = store.persist_plan(requester, pending_plan)
    time.sleep(0.35)
    pending_status = store.get_status(requester, approval_id=pending_id)
    assert pending_status["status"] == "expired"
    with pytest.raises(PermissionError, match="not_approvable"):
        store.approve(approver, approval_id=pending_id, payload=pending_plan.payload)

    approval_plan = prepare("SYNTH-EXPIRED-APPROVAL")
    approval_id = store.persist_plan(requester, approval_plan)
    time.sleep(0.35)
    with pytest.raises(PermissionError, match="not_approvable"):
        store.approve(approver, approval_id=approval_id, payload=approval_plan.payload)
    assert store.get_status(requester, approval_id=approval_id)["status"] == "expired"

    consumed_plan = prepare("SYNTH-EXPIRED-CONSUME")
    consumed_id = store.persist_plan(requester, consumed_plan)
    store.approve(approver, approval_id=consumed_id, payload=consumed_plan.payload)
    time.sleep(0.35)
    with pytest.raises(PermissionError, match="not_approved_expired_or_consumed"):
        store.consume_to_outbox(
            requester, approval_id=consumed_id, destination="crm",
        )
    assert store.get_status(requester, approval_id=consumed_id)["status"] == "expired"



class IntegrationModelProvider:
    def complete(self, model_name, prompt, max_output_tokens):
        return ModelResponse("Synthetic budgeted response", 100, 40)


def test_budgeted_model_gateway_reserves_and_settles_postgres_monthly_budget(tenants):
    _, tenant_b = tenants
    admin = principal(tenant_b, "model-budget-admin", {"model:budget:manage"})
    invoker = principal(tenant_b, "model-budget-user", {"model:invoke"})
    period = datetime.now(UTC).date().replace(day=1)
    store = PostgresModelBudgetStore(RUNTIME_DSN)
    store.configure_budget(
        admin, period_start=period, budget_limit_usd=Decimal("0.01000000"),
    )
    model_gateway = ModelGateway(
        (
            ModelRoute(
                "synthetic-budget-model", "mock-provider", 1.0, 2.0, 1000,
                frozenset({DataClassification.INTERNAL}),
            ),
        ),
        {"mock-provider": IntegrationModelProvider()},
    )
    budgeted = BudgetedModelGateway(
        model_gateway, store, clock=lambda: datetime.now(UTC),
    )
    request = ModelRequest(
        tenant_id=tenant_b,
        subject=invoker.subject,
        model_name="synthetic-budget-model",
        prompt="Summarize synthetic account onboarding signals.",
        estimated_input_tokens=100,
        max_output_tokens=50,
        max_cost_usd=0.01,
        classification=DataClassification.INTERNAL,
        trace_id=f"budgeted-integration-{uuid4()}",
    )
    result = budgeted.invoke(invoker, request)
    assert result.usage.cost_usd == pytest.approx(0.00018)

    with psycopg.connect(ADMIN_DSN) as conn:
        budget = conn.execute(
            """SELECT committed_cost_usd, reserved_cost_usd
               FROM tenant_model_budget_periods
               WHERE tenant_id=%s AND period_start=%s""",
            (tenant_b, period),
        ).fetchone()
        usage = conn.execute(
            """SELECT model_name, provider_name, input_tokens, output_tokens, cost_usd
               FROM model_usage_events WHERE tenant_id=%s AND trace_id=%s""",
            (tenant_b, request.trace_id),
        ).fetchone()
    assert budget[0] == Decimal("0.00018000")
    assert budget[1] == Decimal("0E-8")
    assert usage[0] == "synthetic-budget-model"
    assert usage[2:4] == (100, 40)



def test_model_budget_admin_reconciles_uncertain_pending_reservations(tenants):
    _, tenant_b = tenants
    admin = principal(tenant_b, "budget-reconciler", {"model:budget:manage"})
    invoker = principal(tenant_b, "model-invoker", {"model:invoke"})
    ordinary = principal(tenant_b, "ordinary-user", {"model:invoke"})
    period = date(2027, 2, 1)
    store = PostgresModelBudgetStore(RUNTIME_DSN)
    store.configure_budget(
        admin, period_start=period, budget_limit_usd=Decimal("0.01000000"),
    )

    billed_trace = f"reconcile-billed-{uuid4()}"
    billed_reservation = store.reserve(
        invoker, trace_id=billed_trace, period_start=period,
        estimated_cost_usd=Decimal("0.00200000"),
    )
    usage = ModelUsage(
        model_name="synthetic-reconciled-model",
        provider_name="mock-provider",
        trace_id=billed_trace,
        input_tokens=120,
        output_tokens=40,
        cost_usd=0.0015,
        budget_exceeded=False,
    )
    usage_id = store.reconcile_pending(
        admin,
        reservation_id=billed_reservation,
        usage=usage,
        classification=DataClassification.INTERNAL,
    )
    assert usage_id

    released_trace = f"reconcile-release-{uuid4()}"
    released_reservation = store.reserve(
        invoker, trace_id=released_trace, period_start=period,
        estimated_cost_usd=Decimal("0.00100000"),
    )
    with pytest.raises(PermissionError, match="required_scope_missing"):
        store.reconcile_pending(ordinary, reservation_id=released_reservation)
    assert store.reconcile_pending(
        admin, reservation_id=released_reservation,
    ) == "released"

    with psycopg.connect(ADMIN_DSN) as conn:
        budget = conn.execute(
            """SELECT committed_cost_usd, reserved_cost_usd
               FROM tenant_model_budget_periods
               WHERE tenant_id=%s AND period_start=%s""",
            (tenant_b, period),
        ).fetchone()
        billed = conn.execute(
            """SELECT subject_id, cost_usd FROM model_usage_events
               WHERE tenant_id=%s AND usage_id=%s""",
            (tenant_b, usage_id),
        ).fetchone()
        released = conn.execute(
            """SELECT status FROM model_budget_reservations
               WHERE tenant_id=%s AND reservation_id=%s""",
            (tenant_b, released_reservation),
        ).fetchone()
    assert budget == (Decimal("0.00150000"), Decimal("0E-8"))
    assert billed == ("model-invoker", Decimal("0.00150000"))
    assert released[0] == "released"
