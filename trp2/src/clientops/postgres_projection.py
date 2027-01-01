"""Tenant-scoped, rebuildable CQRS case projection from the append-only event log."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from clientops.domain import CaseEvent, CaseState, EventType, apply_event
from clientops.identity import AuthenticatedPrincipal


@dataclass(frozen=True)
class ProjectionResult:
    case_id: str
    last_event_sequence: int
    status: str
    replayed_events: int


class PostgresCaseProjector:
    """Rebuild a case projection atomically from its tenant-scoped event stream.

    Rebuild-from-source is intentionally favored over a fragile partial reducer in this
    reference implementation. The append-only event log remains the source of truth.
    """

    def __init__(self, conninfo: str) -> None:
        if not conninfo:
            raise ValueError("postgres_connection_string_required")
        self.conninfo = conninfo

    def _connect(self):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError("install clientops-intelligence[postgres]") from exc
        return psycopg.connect(self.conninfo, row_factory=dict_row)

    @staticmethod
    def _tenant(value: str) -> str:
        return str(UUID(value))

    def project_case(
        self,
        principal: AuthenticatedPrincipal,
        *,
        case_id: str,
    ) -> ProjectionResult:
        principal.require("cases:project")
        if not case_id.strip():
            raise ValueError("case_id_required")
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            projection = conn.execute(
                """SELECT case_id, customer_ref, request_type, status, summary,
                          proposed_action, approval_id, last_event_sequence
                   FROM case_projection
                   WHERE tenant_id=%s AND case_id=%s
                   FOR UPDATE""",
                (tenant, case_id),
            ).fetchone()
            if projection is None:
                state = None
                last_sequence = 0
            else:
                proposed_action = projection["proposed_action"]
                if isinstance(proposed_action, str):
                    proposed_action = json.loads(proposed_action)
                state = CaseState(
                    case_id=projection["case_id"],
                    status=projection["status"],
                    customer_ref=projection["customer_ref"],
                    request_type=projection["request_type"],
                    summary=projection["summary"],
                    proposed_action=proposed_action,
                    approval_id=projection["approval_id"],
                )
                last_sequence = projection["last_event_sequence"]

            rows = conn.execute(
                """SELECT sequence, event_id, case_id, event_type, occurred_at,
                          payload, idempotency_key
                   FROM case_events
                   WHERE tenant_id=%s AND case_id=%s AND sequence > %s
                   ORDER BY sequence""",
                (tenant, case_id, last_sequence),
            ).fetchall()
            if not rows:
                if state is None:
                    raise ValueError("case_not_found")
                return ProjectionResult(
                    case_id=case_id,
                    last_event_sequence=last_sequence,
                    status=state.status,
                    replayed_events=0,
                )

            for row in rows:
                payload = row["payload"]
                if isinstance(payload, str):
                    payload = json.loads(payload)
                event = CaseEvent(
                    event_id=str(row["event_id"]),
                    case_id=row["case_id"],
                    event_type=EventType(row["event_type"]),
                    occurred_at=row["occurred_at"].isoformat(),
                    payload=payload,
                    idempotency_key=row["idempotency_key"],
                )
                state = apply_event(state, event)
            assert state is not None
            last_sequence = rows[-1]["sequence"]
            conn.execute(
                """INSERT INTO case_projection
                   (tenant_id, case_id, customer_ref, request_type, status, summary,
                    proposed_action, approval_id, last_event_sequence, updated_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, now())
                   ON CONFLICT (tenant_id, case_id) DO UPDATE
                   SET customer_ref=EXCLUDED.customer_ref,
                       request_type=EXCLUDED.request_type,
                       status=EXCLUDED.status,
                       summary=EXCLUDED.summary,
                       proposed_action=EXCLUDED.proposed_action,
                       approval_id=EXCLUDED.approval_id,
                       last_event_sequence=EXCLUDED.last_event_sequence,
                       updated_at=now()
                   WHERE case_projection.last_event_sequence <= EXCLUDED.last_event_sequence""",
                (
                    tenant, state.case_id, state.customer_ref, state.request_type,
                    state.status, state.summary,
                    json.dumps(state.proposed_action, sort_keys=True)
                    if state.proposed_action is not None else None,
                    state.approval_id, last_sequence,
                ),
            )
        return ProjectionResult(
            case_id=case_id,
            last_event_sequence=last_sequence,
            status=state.status,
            replayed_events=len(events),
        )

    def get_projection(
        self,
        principal: AuthenticatedPrincipal,
        *,
        case_id: str,
    ) -> dict[str, Any] | None:
        principal.require("cases:read")
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            row = conn.execute(
                """SELECT case_id, customer_ref, request_type, status, summary,
                          proposed_action, approval_id, last_event_sequence, updated_at
                   FROM case_projection WHERE tenant_id=%s AND case_id=%s""",
                (tenant, case_id),
            ).fetchone()
        if row is None:
            return None
        return dict(row)
