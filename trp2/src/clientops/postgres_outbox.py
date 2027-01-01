"""Tenant-scoped PostgreSQL outbox leasing and delivery state adapter."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from clientops.identity import AuthenticatedPrincipal


@dataclass(frozen=True)
class OutboxCommand:
    outbox_id: str
    approval_id: str
    action_id: str
    destination: str
    command: dict[str, Any]
    attempts: int
    lease_expires_at: str


class PostgresOutboxWorker:
    """Lease approved commands and record delivery/retry outcomes.

    The adapter does not make network calls. A worker process must call the
    destination adapter after leasing and pass the external receipt to mark_delivered.
    """

    def __init__(
        self,
        conninfo: str,
        *,
        allowed_destinations: frozenset[str] = frozenset({"crm", "support"}),
    ) -> None:
        if not conninfo:
            raise ValueError("postgres_connection_string_required")
        if not allowed_destinations:
            raise ValueError("outbox_destination_allowlist_required")
        self.conninfo = conninfo
        self.allowed_destinations = allowed_destinations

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

    def lease_batch(
        self,
        principal: AuthenticatedPrincipal,
        *,
        worker_id: str,
        batch_size: int = 10,
        max_attempts: int = 5,
        lease_duration: timedelta = timedelta(minutes=2),
        destinations: frozenset[str] | None = None,
    ) -> list[OutboxCommand]:
        principal.require("outbox:lease")
        if not worker_id.strip() or not 1 <= batch_size <= 100:
            raise ValueError("invalid_worker_or_batch_size")
        if max_attempts < 1:
            raise ValueError("invalid_max_attempts")
        if lease_duration.total_seconds() <= 0:
            raise ValueError("lease_duration_must_be_positive")
        selected_destinations = self.allowed_destinations
        if destinations is not None:
            selected_destinations = selected_destinations.intersection(destinations)
        if not selected_destinations:
            return []
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            conn.execute(
                """UPDATE action_execution_outbox
                   SET status='dead_letter', leased_by=NULL, lease_expires_at=NULL,
                       last_error=COALESCE(last_error, 'lease_expired_after_max_attempts')
                   WHERE tenant_id=%s AND status='leased'
                     AND lease_expires_at <= now() AND attempts >= %s
                     AND destination = ANY(%s)""",
                (tenant, max_attempts, sorted(selected_destinations)),
            )
            rows = conn.execute(
                """WITH candidates AS (
                     SELECT tenant_id, outbox_id
                     FROM action_execution_outbox
                     WHERE tenant_id=%s AND destination = ANY(%s)
                       AND available_at <= now() AND attempts < %s
                       AND (status='pending' OR
                            (status='leased' AND lease_expires_at <= now()))
                     ORDER BY available_at, created_at
                     LIMIT %s
                     FOR UPDATE SKIP LOCKED
                   )
                   UPDATE action_execution_outbox AS outbox
                   SET status='leased', leased_by=%s,
                       lease_expires_at=now() + %s,
                       attempts=attempts + 1
                   FROM candidates
                   WHERE outbox.tenant_id=candidates.tenant_id
                     AND outbox.outbox_id=candidates.outbox_id
                   RETURNING outbox.outbox_id, outbox.approval_id, outbox.action_id,
                             outbox.destination, outbox.command, outbox.attempts,
                             outbox.lease_expires_at""",
                (tenant, sorted(selected_destinations), max_attempts,
                 batch_size, worker_id, lease_duration),
            ).fetchall()
        result = []
        for row in rows:
            command = row["command"]
            if isinstance(command, str):
                command = json.loads(command)
            result.append(OutboxCommand(
                outbox_id=str(row["outbox_id"]),
                approval_id=str(row["approval_id"]),
                action_id=str(row["action_id"]),
                destination=row["destination"],
                command=command,
                attempts=row["attempts"],
                lease_expires_at=row["lease_expires_at"].isoformat(),
            ))
        return result

    def mark_delivered(
        self,
        principal: AuthenticatedPrincipal,
        *,
        worker_id: str,
        outbox_id: str,
        receipt: dict[str, Any] | None = None,
    ) -> bool:
        principal.require("outbox:deliver")
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            receipt_json = json.dumps(receipt, sort_keys=True) if receipt is not None else None
            row = conn.execute(
                """UPDATE action_execution_outbox
                   SET status='delivered', delivered_at=now(), external_receipt=%s::jsonb,
                       leased_by=NULL, lease_expires_at=NULL, last_error=NULL
                   WHERE tenant_id=%s AND outbox_id=%s
                     AND status='leased' AND leased_by=%s AND lease_expires_at > now()
                   RETURNING outbox_id""",
                (receipt_json, tenant, outbox_id, worker_id),
            ).fetchone()
        return row is not None

    def mark_failed(
        self,
        principal: AuthenticatedPrincipal,
        *,
        worker_id: str,
        outbox_id: str,
        error: str,
        max_attempts: int = 5,
        retry_delay: timedelta = timedelta(seconds=30),
    ) -> str:
        principal.require("outbox:deliver")
        if max_attempts < 1 or retry_delay.total_seconds() < 0:
            raise ValueError("invalid_retry_policy")
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            row = conn.execute(
                """UPDATE action_execution_outbox
                   SET status=CASE WHEN attempts >= %s THEN 'dead_letter' ELSE 'pending' END,
                       available_at=CASE WHEN attempts >= %s THEN available_at ELSE now() + %s END,
                       leased_by=NULL, lease_expires_at=NULL, last_error=%s
                   WHERE tenant_id=%s AND outbox_id=%s
                     AND status='leased' AND leased_by=%s AND lease_expires_at > now()
                   RETURNING status""",
                (max_attempts, max_attempts, retry_delay, error[:2000], tenant, outbox_id, worker_id),
            ).fetchone()
        if row is None:
            raise PermissionError("outbox_lease_not_owned_or_expired")
        return row["status"]
