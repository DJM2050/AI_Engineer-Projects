"""Authenticated PostgreSQL-backed case API factory.

The existing api.py remains a local SQLite demonstration. This factory is the protected
API path for deployments that provide a configured OIDC authenticator and PostgreSQL store.
"""

import hashlib
from typing import Annotated, Any, Literal
from uuid import UUID, uuid5

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from clientops.agent_runtime import ActionRuntime
from clientops.auth_dependencies import create_oidc_principal_dependency
from clientops.domain import EventType, new_event, replay
from clientops.identity import AuthenticatedPrincipal
from clientops.oidc import OIDCAuthenticator
from clientops.policy import ExecutionBudget
from clientops.postgres_approvals import PostgresApprovalStore
from clientops.postgres_store import PostgresEventStore


class CreateCaseRequest(BaseModel):
    customer_ref: str = Field(min_length=3, max_length=100)
    request_type: str = Field(min_length=2, max_length=80)
    summary: str = Field(min_length=5, max_length=2000)


class ProposeActionRequest(BaseModel):
    tool_name: str = Field(min_length=3, max_length=120)
    payload: dict[str, Any]
    estimated_tokens: int = Field(default=100, ge=0, le=4000)


class ApprovalPayloadRequest(BaseModel):
    payload: dict[str, Any]


class ConsumeApprovalRequest(BaseModel):
    destination: Literal["crm", "support"]


def _require_scope(principal: AuthenticatedPrincipal, scope: str) -> None:
    try:
        principal.require(scope)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="insufficient_scope") from exc


def create_postgres_app(
    authenticator: OIDCAuthenticator,
    event_store: PostgresEventStore,
    *,
    action_runtime: ActionRuntime | None = None,
    approval_store: PostgresApprovalStore | None = None,
    execution_budget: ExecutionBudget | None = None,
) -> FastAPI:
    """Build an authenticated API over tenant-scoped PostgreSQL event and approval stores."""
    if (action_runtime is None) != (approval_store is None):
        raise ValueError("action_runtime_and_approval_store_must_be_configured_together")
    app = FastAPI(title="ClientOps Intelligence API", version="0.3.0")
    effective_budget = execution_budget or ExecutionBudget(10, 4000)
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


    if action_runtime is not None and approval_store is not None:
        @app.post("/cases/{case_id}/actions", status_code=202)
        def propose_action(
            case_id: str,
            request: ProposeActionRequest,
            principal: Annotated[AuthenticatedPrincipal, Depends(principal_dependency)],
            idempotency_key: str = Header(
                alias="Idempotency-Key", min_length=8, max_length=160,
            ),
        ) -> dict:
            _require_scope(principal, "actions:propose")
            if not event_store.list_events(principal.tenant_id, case_id):
                raise HTTPException(status_code=404, detail="case_not_found")
            payload = dict(request.payload)
            supplied_case_id = payload.get("case_id")
            if supplied_case_id not in (None, case_id):
                raise HTTPException(status_code=409, detail="case_binding_mismatch")
            payload["case_id"] = case_id
            scoped_key = hashlib.sha256(
                f"{principal.subject}\\0{case_id}\\0{idempotency_key}".encode("utf-8")
            ).hexdigest()
            namespace = UUID(principal.tenant_id)
            action_id = str(uuid5(namespace, f"action:{scoped_key}"))
            approval_id = str(uuid5(namespace, f"approval:{scoped_key}"))
            try:
                plan = action_runtime.prepare(
                    principal,
                    tool_name=request.tool_name,
                    payload=payload,
                    idempotency_key=scoped_key,
                    budget=effective_budget,
                    estimated_tokens=request.estimated_tokens,
                    action_id=action_id,
                    approval_id=approval_id,
                    track_in_memory=False,
                )
            except PermissionError as exc:
                status_code = 429 if str(exc) in {
                    "tool_call_budget_exhausted", "token_budget_exhausted",
                } else 403
                raise HTTPException(
                    status_code=status_code, detail="action_policy_denied",
                ) from exc
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="invalid_action_proposal") from exc
            try:
                persisted_id = approval_store.persist_plan(principal, plan)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail="action_policy_denied") from exc
            except ValueError as exc:
                raise HTTPException(status_code=409, detail="action_idempotency_conflict") from exc
            if persisted_id != plan.approval_id:
                raise HTTPException(status_code=409, detail="approval_identifier_conflict")
            return {
                "action_id": plan.action_id,
                "approval_id": plan.approval_id,
                "payload_digest": plan.payload_digest,
            }

        @app.get("/approvals/{approval_id}")
        def get_approval(
            approval_id: str,
            principal: Annotated[AuthenticatedPrincipal, Depends(principal_dependency)],
        ) -> dict:
            _require_scope(principal, "actions:read")
            try:
                return approval_store.get_status(principal, approval_id=approval_id)
            except ValueError as exc:
                raise HTTPException(status_code=404, detail="approval_not_found") from exc

        @app.post("/approvals/{approval_id}/approve")
        def approve_action(
            approval_id: str,
            request: ApprovalPayloadRequest,
            principal: Annotated[AuthenticatedPrincipal, Depends(principal_dependency)],
        ) -> dict:
            try:
                approved_id = approval_store.approve(
                    principal, approval_id=approval_id, payload=request.payload,
                )
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail="approval_not_permitted") from exc
            return {"approval_id": approved_id, "status": "approved"}

        @app.post("/approvals/{approval_id}/consume", status_code=202)
        def consume_approval(
            approval_id: str,
            request: ConsumeApprovalRequest,
            principal: Annotated[AuthenticatedPrincipal, Depends(principal_dependency)],
        ) -> dict:
            try:
                outbox_id = approval_store.consume_to_outbox(
                    principal, approval_id=approval_id, destination=request.destination,
                )
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail="action_execution_not_permitted") from exc
            except ValueError as exc:
                raise HTTPException(status_code=409, detail="approval_not_consumable") from exc
            return {"outbox_id": outbox_id, "status": "queued"}

    return app
