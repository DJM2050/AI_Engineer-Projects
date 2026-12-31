import pytest

from clientops.connectors import MockCRM, MockSupport


def test_mock_crm_upsert_is_idempotent():
    crm = MockCRM()
    first = crm.upsert_account("acct-1", {"name": "Northstar"}, "crm-key-001")
    duplicate = crm.upsert_account("acct-1", {"name": "Northstar"}, "crm-key-001")
    assert first.created is True
    assert duplicate.created is False
    assert len(crm.accounts) == 1


def test_mock_crm_rejects_idempotency_key_reuse_for_other_account():
    crm = MockCRM()
    crm.upsert_account("acct-1", {"name": "Northstar"}, "crm-key-002")
    with pytest.raises(ValueError, match="connector_idempotency_key_reused"):
        crm.upsert_account("acct-2", {"name": "Other"}, "crm-key-002")


def test_mock_support_ticket_is_idempotent():
    support = MockSupport()
    first = support.create_ticket("acct-1", "Onboarding blocked", "high", "ticket-key-001")
    duplicate = support.create_ticket("acct-1", "Onboarding blocked", "high", "ticket-key-001")
    assert first.external_id == duplicate.external_id
    assert first.created is True
    assert duplicate.created is False
    assert len(support.tickets) == 1


def test_mock_support_rejects_changed_command():
    support = MockSupport()
    support.create_ticket("acct-1", "Onboarding blocked", "high", "ticket-key-002")
    with pytest.raises(ValueError, match="connector_idempotency_key_reused"):
        support.create_ticket("acct-1", "Different request", "high", "ticket-key-002")


def test_mock_support_rejects_unsupported_priority():
    support = MockSupport()
    with pytest.raises(ValueError, match="unsupported_ticket_priority"):
        support.create_ticket("acct-1", "Issue", "critical-now", "ticket-key-003")
