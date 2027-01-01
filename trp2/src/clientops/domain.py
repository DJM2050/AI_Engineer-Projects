"""Domain model for the ClientOps event-sourced workflow."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4


class EventType(StrEnum):
    CASE_CREATED = "case.created"
    EXTRACTION_COMPLETED = "extraction.completed"
    ACTION_PROPOSED = "action.proposed"
    ACTION_APPROVED = "action.approved"
    ACTION_REJECTED = "action.rejected"


@dataclass(frozen=True)
class CaseEvent:
    event_id: str
    case_id: str
    event_type: EventType
    occurred_at: str
    payload: dict[str, Any]
    idempotency_key: str


@dataclass(frozen=True)
class CaseState:
    case_id: str
    status: str
    customer_ref: str
    request_type: str
    summary: str
    proposed_action: dict[str, Any] | None = None
    approval_id: str | None = None


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def new_event(
    case_id: str, event_type: EventType, payload: dict[str, Any], idempotency_key: str
) -> CaseEvent:
    return CaseEvent(
        event_id=str(uuid4()),
        case_id=case_id,
        event_type=event_type,
        occurred_at=utc_now(),
        payload=payload,
        idempotency_key=idempotency_key,
    )


def apply_event(state: CaseState | None, event: CaseEvent) -> CaseState:
    """Apply one validated event to a case state; shared by replay and projections."""
    from dataclasses import replace

    if event.event_type == EventType.CASE_CREATED:
        if state is not None:
            raise ValueError("duplicate_case_created")
        return CaseState(
            case_id=event.case_id,
            status="open",
            customer_ref=str(event.payload["customer_ref"]),
            request_type=str(event.payload["request_type"]),
            summary=str(event.payload["summary"]),
        )
    if state is None:
        raise ValueError("case_must_be_created_first")
    if event.case_id != state.case_id:
        raise ValueError("event_case_mismatch")
    if event.event_type == EventType.EXTRACTION_COMPLETED:
        return replace(state, status="extracted")
    if event.event_type == EventType.ACTION_PROPOSED:
        if state.status not in {"open", "extracted"}:
            raise ValueError("action_cannot_be_proposed_in_current_state")
        return replace(state, status="awaiting_approval", proposed_action=event.payload)
    if event.event_type == EventType.ACTION_APPROVED:
        if state.status != "awaiting_approval":
            raise ValueError("approval_requires_pending_action")
        return replace(state, status="approved", approval_id=str(event.payload["approval_id"]))
    if event.event_type == EventType.ACTION_REJECTED:
        if state.status != "awaiting_approval":
            raise ValueError("rejection_requires_pending_action")
        return replace(state, status="rejected")
    raise ValueError("unsupported_case_event_type")


def replay(case_id: str, events: list[CaseEvent]) -> CaseState:
    if not events:
        raise ValueError("case_not_found")
    state: CaseState | None = None
    for event in events:
        if event.case_id != case_id:
            raise ValueError("event_case_mismatch")
        state = apply_event(state, event)
    assert state is not None
    return state
