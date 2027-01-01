"""PostgreSQL event repository with transaction-scoped tenant context."""
from __future__ import annotations

import json
from uuid import UUID

from clientops.domain import CaseEvent, EventType


class PostgresEventStore:
    """Tenant-scoped repository. Requires psycopg 3 and the migration in migrations/.

    The caller must pass tenant_id and actor_id from verified authentication context.
    This class never reads tenant identity from an event payload or HTTP header.
    """

    def __init__(self, conninfo: str):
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

    def append(self, tenant_id: str, actor_id: str, event: CaseEvent) -> bool:
        tenant = self._tenant(tenant_id)
        if not actor_id or not actor_id.strip():
            raise ValueError("authenticated_actor_required")
        payload = json.dumps(event.payload, sort_keys=True)
        with self._connect() as conn, conn.transaction():
                conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
                # Acquire the aggregate lock before the identity sequence is allocated.
                # This preserves per-case sequence/commit order for repository writers.
                conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{tenant}:{event.case_id}",),
                )
                cur = conn.execute(
                    """INSERT INTO case_events
                       (tenant_id, event_id, case_id, event_type, occurred_at, payload,
                        idempotency_key, actor_id)
                       VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s)
                       ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
                       RETURNING event_id""",
                    (tenant, event.event_id, event.case_id, event.event_type.value,
                     event.occurred_at, payload, event.idempotency_key, actor_id.strip()),
                )
                if cur.fetchone() is not None:
                    return True
                existing = conn.execute(
                    """SELECT case_id, event_type, payload
                       FROM case_events
                       WHERE tenant_id=%s AND idempotency_key=%s""",
                    (tenant, event.idempotency_key),
                ).fetchone()
                if existing is None:
                    raise ValueError("event_id_conflict_or_event_not_visible")
                existing_payload = existing["payload"]
                if isinstance(existing_payload, str):
                    existing_payload = json.loads(existing_payload)
                if (existing["case_id"] != event.case_id
                    or existing["event_type"] != event.event_type.value
                    or existing_payload != event.payload):
                    raise ValueError("idempotency_key_reused_for_different_command")
                return False

    def list_events(self, tenant_id: str, case_id: str) -> list[CaseEvent]:
        tenant = self._tenant(tenant_id)
        with self._connect() as conn, conn.transaction():
                conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
                rows = conn.execute(
                    """SELECT event_id, case_id, event_type, occurred_at, payload, idempotency_key
                       FROM case_events WHERE tenant_id=%s AND case_id=%s ORDER BY sequence""",
                    (tenant, case_id),
                ).fetchall()
        events = []
        for row in rows:
            payload = row["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            events.append(CaseEvent(
                event_id=str(row["event_id"]), case_id=row["case_id"],
                event_type=EventType(row["event_type"]),
                occurred_at=row["occurred_at"].isoformat(), payload=payload,
                idempotency_key=row["idempotency_key"],
            ))
        return events
