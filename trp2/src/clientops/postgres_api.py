"""Authenticated PostgreSQL-backed case API factory.

The existing api.py remains a local SQLite demonstration. This factory is the protected
API path for deployments that provide a configured OIDC authenticator and PostgreSQL store.
"""
from __future__ import annotations

from typing import Annotated
from uuid import UUID, uuid5

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from clientops.auth_dependencies import create_oidc_principal_dependency
from clientops.domain import EventType, new_event, replay
from clientops.identity import AuthenticatedPrincipal
from clientops.oidc import OIDCAuthenticator
from clientops.postgres_store import PostgresEventStore


class CreateCaseRequest(BaseModel):
    customer_ref: str = Field(min_length=3, max_length=100)
    request_type: str = Field(min_length=2, max_length=80)
    summary: str = Field(min_length=5, max_length=2000)


def _require_scope(principal: AuthenticatedPrincipal, scope: str) -> None:
    try:
        principal.require(scope)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="insufficient_scope") from exc


def create_postgres_app(
    authenticator: OIDCAuthenticator,
    event_store: PostgresEventStore,
) -> FastAPI:
    """Build an authenticated API over tenant-scoped PostgreSQL event persistence."""
    app = FastAPI(title="ClientOps Intelligence API", version="0.2.0")
    principal_dependency = create_oidc_principal_dependency(authenticator)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "clientops-intelligence"}

    @app.post("/cases", status_code=201)
    def create_case(
        request: CreateCaseRequest,
        principal: Annotated[AuthenticatedPrincipal, Depends(principal_dependency)],
        idempotency_key: str = Header(
            alias="Idempotency-Key", min_length=8, max_length=160,
        ),
    ) -> dict:
        _require_scope(principal, "cases:write")
        case_id = str(uuid5(UUID(principal.tenant_id), idempotency_key))
        event = new_event(
            case_id,
            EventType.CASE_CREATED,
            request.model_dump(),
            idempotency_key,
        )
        try:
            inserted = event_store.append(principal.tenant_id, principal.subject, event)
            state = replay(
                case_id, event_store.list_events(principal.tenant_id, case_id),
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"created": inserted, "case_id": case_id, "case": state.__dict__}

    @app.get("/cases/{case_id}/events")
    def get_case_events(
        case_id: str,
        principal: Annotated[AuthenticatedPrincipal, Depends(principal_dependency)],
    ) -> dict:
        _require_scope(principal, "cases:read")
        events = event_store.list_events(principal.tenant_id, case_id)
        if not events:
            raise HTTPException(status_code=404, detail="case_not_found")
        state = replay(case_id, events)
        return {
            "case": state.__dict__,
            "events": [
                {**event.__dict__, "event_type": event.event_type.value}
                for event in events
            ],
        }

    return app
