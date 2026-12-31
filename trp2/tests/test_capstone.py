from clientops.domain import EventType, new_event, replay
from clientops.extraction import extract_text_fields
from clientops.store import EventStore


def test_case_event_replay_and_approval(tmp_path):
    store = EventStore(str(tmp_path / "events.db"))
    created = new_event("SYNTH-1", EventType.CASE_CREATED, {
        "customer_ref": "SYNTH-1",
        "request_type": "onboarding",
        "summary": "Synthetic onboarding request",
    }, "create-0001")
    assert store.append(created) is True
    assert store.append(created) is False

    proposed = new_event("SYNTH-1", EventType.ACTION_PROPOSED, {
        "action_type": "create_ticket",
        "target_system": "mock_crm",
        "parameters": {"priority": "normal"},
    }, "proposal-0001")
    assert store.append(proposed) is True
    approved = new_event("SYNTH-1", EventType.ACTION_APPROVED, {
        "approval_id": "human-approval-0001",
    }, "approval-0001")
    assert store.append(approved) is True

    state = replay("SYNTH-1", store.list_events("SYNTH-1"))
    assert state.status == "approved"
    assert state.approval_id == "human-approval-0001"


def test_reused_idempotency_key_with_changed_payload_is_rejected(tmp_path):
    store = EventStore(str(tmp_path / "idempotency.db"))
    first = new_event("SYNTH-5", EventType.CASE_CREATED, {
        "customer_ref": "SYNTH-5",
        "request_type": "onboarding",
        "summary": "First request",
    }, "same-key-0001")
    second = new_event("SYNTH-5", EventType.CASE_CREATED, {
        "customer_ref": "SYNTH-5",
        "request_type": "onboarding",
        "summary": "Changed request",
    }, "same-key-0001")
    assert store.append(first) is True
    try:
        store.append(second)
    except ValueError as exc:
        assert str(exc) == "idempotency_key_reused_for_different_command"
    else:
        raise AssertionError("changed command payload was accepted")


def test_invalid_approval_transition_fails_closed():
    created = new_event("SYNTH-2", EventType.CASE_CREATED, {
        "customer_ref": "SYNTH-2",
        "request_type": "support",
        "summary": "Synthetic support request",
    }, "create-0002")
    approved = new_event("SYNTH-2", EventType.ACTION_APPROVED, {
        "approval_id": "human-approval-0002",
    }, "approval-0002")
    try:
        replay("SYNTH-2", [created, approved])
    except ValueError as exc:
        assert str(exc) == "approval_requires_pending_action"
    else:
        raise AssertionError("invalid transition was accepted")


def test_extraction_routes_incomplete_text_to_review():
    result = extract_text_fields("Customer Ref: SYNTH-3")
    assert result.fields["customer_ref"] == "SYNTH-3"
    assert result.needs_review is True
    assert result.missing_fields == ("request_type",)


def test_extraction_accepts_complete_synthetic_form():
    result = extract_text_fields(
        "Customer Ref: SYNTH-4\nRequest Type: onboarding\nEmail: user@example.test"
    )
    assert result.confidence == 1.0
    assert result.needs_review is False
    assert result.fields["contact_email"] == "user@example.test"
