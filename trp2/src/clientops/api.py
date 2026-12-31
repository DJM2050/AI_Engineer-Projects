"""HTTP boundary for the ClientOps capstone."""
from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from clientops.domain import EventType, new_event, replay
from clientops.store import EventStore

app = FastAPI(title="ClientOps Intelligence API", version="0.1.0")
store = EventStore(os.getenv("CLIENTOPS_DB_PATH", "clientops.db"))


class CreateCase(BaseModel):
    customer_ref: str = Field(min_length=3, max_length=100)
    request_type: str = Field(min_length=2, max_length=80)
    summary: str = Field(min_length=5, max_length=2000)


class ActionProposal(BaseModel):
    action_type: str = Field(min_length=2, max_length=80)
    target_system: str = Field(min_length=2, max_length=80)
    parameters: dict[str, Any] = Field(default_factory=dict)


class Approval(BaseModel):
    approval_id: str = Field(min_length=8, max_length=120)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "clientops-intelligence"}


@app.post("/cases", status_code=201)
def create_case(
    request: CreateCase,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=160),
):
    event = new_event(
        request.customer_ref,
        EventType.CASE_CREATED,
        request.model_dump(),
        idempotency_key,
    )
    try:
        inserted = store.append(event)
        state = replay(request.customer_ref, store.list_events(request.customer_ref))
        return {"created": inserted, "case": state.__dict__}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/cases/{case_id}/events")
def get_events(case_id: str):
    events = store.list_events(case_id)
    if not events:
        raise HTTPException(status_code=404, detail="case_not_found")
    state = replay(case_id, events)
    return {"case": state.__dict__, "events": [
        {**event.__dict__, "event_type": event.event_type.value} for event in events
    ]}


@app.post("/cases/{case_id}/actions", status_code=202)
def propose_action(
    case_id: str,
    proposal: ActionProposal,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=160),
):
    try:
        state = replay(case_id, store.list_events(case_id))
        if state.status not in {"open", "extracted"}:
            raise ValueError("case_not_ready_for_action")
        store.append(new_event(case_id, EventType.ACTION_PROPOSED,
                               proposal.model_dump(), idempotency_key))
        return {"status": "awaiting_approval", "side_effect_executed": False}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/cases/{case_id}/approve")
def approve_action(
    case_id: str,
    approval: Approval,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=160),
):
    try:
        state = replay(case_id, store.list_events(case_id))
        if state.status != "awaiting_approval":
            raise ValueError("no_pending_action")
        store.append(new_event(case_id, EventType.ACTION_APPROVED,
                               approval.model_dump(), idempotency_key))
        # Approval is recorded only. A separately configured adapter and release policy
        # must authorize and execute the external side effect.
        return {"status": "approved", "side_effect_executed": False}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
