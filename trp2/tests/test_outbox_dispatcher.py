import hashlib
import json

import pytest

from clientops.connectors import MockCRM, MockSupport
from clientops.identity import AuthenticatedPrincipal
from clientops.outbox_dispatcher import OutboxDispatcher
from clientops.postgres_outbox import OutboxCommand

TENANT = "11111111-1111-4111-8111-111111111111"


def principal():
    return AuthenticatedPrincipal(
        "worker-1", TENANT, frozenset({"outbox:lease", "outbox:deliver"}),
    )


def command(destination, tool_name, payload, *, attempts=1, digest=None):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return OutboxCommand(
        outbox_id=f"outbox-{destination}-{attempts}",
        approval_id="approval-1",
        action_id="action-1",
        destination=destination,
        command={
            "tool_name": tool_name,
            "payload": payload,
            "payload_digest": digest or hashlib.sha256(encoded).hexdigest(),
            "idempotency_key": "idempotency-1",
        },
        attempts=attempts,
        lease_expires_at="2027-01-01T00:00:00+00:00",
    )


class FakeWorker:
    def __init__(self, items, *, delivered=True, failure_status="pending"):
        self.items = items
        self.delivered = delivered
        self.failure_status = failure_status
        self.delivered_ids = []
        self.receipts = []
        self.failed = []
        self.lease_kwargs = None

    def lease_batch(self, principal, **kwargs):
        self.lease_kwargs = kwargs
        destinations = kwargs.get("destinations")
        if destinations is None:
            return self.items
        return [item for item in self.items if item.destination in destinations]

    def mark_delivered(self, principal, *, worker_id, outbox_id, receipt=None):
        self.delivered_ids.append(outbox_id)
        self.receipts.append(receipt)
        return self.delivered

    def mark_failed(self, principal, **kwargs):
        self.failed.append(kwargs)
        return self.failure_status


def test_dispatcher_executes_allowlisted_crm_command_and_marks_delivered():
    item = command(
        "crm", "crm.account.upsert",
        {"account_ref": "SYNTH-1001", "fields": {"status": "ready"}},
    )
    crm = MockCRM()
    worker = FakeWorker([item])
    result = OutboxDispatcher(crm=crm).dispatch_batch(
        worker, principal(), worker_id="worker-1",
    )
    assert result.leased == 1
    assert result.delivered == 1
    assert crm.accounts["SYNTH-1001"] == {"status": "ready"}
    assert worker.delivered_ids == [item.outbox_id]
    assert worker.receipts[0]["system"] == "mock_crm"
    assert worker.lease_kwargs["destinations"] == frozenset({"crm"})


def test_dispatcher_executes_allowlisted_support_command():
    item = command(
        "support", "support.ticket.create",
        {"case_ref": "CASE-1001", "summary": "Onboarding issue", "priority": "high"},
    )
    support = MockSupport()
    worker = FakeWorker([item])
    result = OutboxDispatcher(support=support).dispatch_batch(
        worker, principal(), worker_id="worker-1",
    )
    assert result.delivered == 1
    assert support.tickets["MOCK-00001"]["priority"] == "high"


def test_invalid_digest_is_dead_lettered_without_connector_call():
    item = command(
        "crm", "crm.account.upsert",
        {"account_ref": "A-1", "fields": {"status": "ready"}},
        digest="invalid",
    )
    crm = MockCRM()
    worker = FakeWorker([item], failure_status="dead_letter")
    result = OutboxDispatcher(crm=crm).dispatch_batch(
        worker, principal(), worker_id="worker-1",
    )
    assert result.dead_lettered == 1
    assert crm.accounts == {}
    assert worker.failed[0]["error"] == "invalid_outbox_command"


def test_transient_connector_failure_is_retried():
    class FailingCRM:
        def upsert_account(self, account_ref, fields, idempotency_key):
            raise RuntimeError("upstream unavailable")

    item = command(
        "crm", "crm.account.upsert",
        {"account_ref": "A-1", "fields": {"status": "ready"}},
    )
    worker = FakeWorker([item], failure_status="pending")
    result = OutboxDispatcher(crm=FailingCRM()).dispatch_batch(
        worker, principal(), worker_id="worker-1",
    )
    assert result.retried == 1
    assert worker.failed[0]["error"] == "connector_failure"


def test_successful_external_effect_with_lost_lease_is_reported_for_idempotent_replay():
    item = command(
        "crm", "crm.account.upsert",
        {"account_ref": "A-1", "fields": {"status": "ready"}},
    )
    crm = MockCRM()
    worker = FakeWorker([item], delivered=False)
    result = OutboxDispatcher(crm=crm).dispatch_batch(
        worker, principal(), worker_id="worker-1",
    )
    assert result.lease_lost == 1
    assert crm.accounts["A-1"] == {"status": "ready"}


def test_wrong_tool_destination_pair_is_dead_lettered():
    item = command(
        "support", "crm.account.upsert",
        {"account_ref": "A-1", "fields": {"status": "ready"}},
    )
    worker = FakeWorker([item], failure_status="dead_letter")
    result = OutboxDispatcher(support=MockSupport()).dispatch_batch(
        worker, principal(), worker_id="worker-1",
    )
    assert result.dead_lettered == 1


def test_retry_after_uncertain_delivery_reuses_idempotency_key():
    item = command(
        "crm", "crm.account.upsert",
        {"account_ref": "A-2", "fields": {"status": "ready"}},
    )
    crm = MockCRM()
    first_worker = FakeWorker([item], delivered=False)
    first = OutboxDispatcher(crm=crm).dispatch_batch(
        first_worker, principal(), worker_id="worker-1",
    )
    assert first.lease_lost == 1
    second_worker = FakeWorker([item], delivered=True)
    second = OutboxDispatcher(crm=crm).dispatch_batch(
        second_worker, principal(), worker_id="worker-2",
    )
    assert second.delivered == 1
    assert len(crm.commands) == 1
    assert crm.accounts["A-2"] == {"status": "ready"}


def test_dispatcher_does_not_lease_destinations_without_configured_adapters():
    support_item = command(
        "support", "support.ticket.create",
        {"case_ref": "CASE-1", "summary": "Issue", "priority": "high"},
    )
    worker = FakeWorker([support_item])
    result = OutboxDispatcher(crm=MockCRM()).dispatch_batch(
        worker, principal(), worker_id="crm-only-worker",
    )
    assert result.leased == 0
    assert result.dead_lettered == 0
    assert worker.lease_kwargs["destinations"] == frozenset({"crm"})


def test_dispatcher_requires_at_least_one_connector():
    with pytest.raises(ValueError, match="no_outbox_connector_configured"):
        OutboxDispatcher().dispatch_batch(
            FakeWorker([]), principal(), worker_id="unconfigured-worker",
        )


def test_unsupported_support_priority_is_dead_lettered_before_connector_call():
    item = command(
        "support", "support.ticket.create",
        {"case_ref": "CASE-UNSAFE", "summary": "Issue", "priority": "critical"},
    )
    support = MockSupport()
    worker = FakeWorker([item], failure_status="dead_letter")
    result = OutboxDispatcher(support=support).dispatch_batch(
        worker, principal(), worker_id="support-worker",
    )
    assert result.dead_lettered == 1
    assert support.tickets == {}
