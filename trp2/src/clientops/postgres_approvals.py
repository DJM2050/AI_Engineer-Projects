"""Durable PostgreSQL approval and outbox handoff adapter."""
from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from clientops.agent_runtime import ActionPlan
from clientops.identity import AuthenticatedPrincipal
from clientops.policy import ToolPolicy


def _payload_digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class PostgresApprovalStore:
    """Persist approval plans and atomically hand approved commands to an outbox.

    The caller must supply a verified principal. The database role must be a
    non-owner role without BYPASSRLS, and migrations 001 + 002 must be applied.
    """

    def __init__(
        self,
        conninfo: str,
        policy: ToolPolicy,
        *,
        allowed_destinations: frozenset[str] = frozenset({"crm", "support"}),
    ) -> None:
        if not conninfo:
            raise ValueError("postgres_connection_string_required")
        if not allowed_destinations:
            raise ValueError("outbox_destination_allowlist_required")
        self.conninfo = conninfo
        self.policy = policy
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

    def persist_plan(self, principal: AuthenticatedPrincipal, plan: ActionPlan) -> str:
        tenant = self._tenant(principal.tenant_id)
        if plan.tenant_id != tenant or plan.requested_by != principal.subject:
            raise PermissionError("approval_plan_principal_mismatch")
        self.policy.require_tool_scope(principal, plan.tool_name)
        if _payload_digest(plan.payload) != plan.payload_digest:
            raise ValueError("approval_plan_payload_digest_mismatch")
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            inserted = conn.execute(
                """INSERT INTO action_approvals
                   (tenant_id, approval_id, action_id, tool_name, payload,
                    payload_digest, idempotency_key, requested_by, expires_at)
                   VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s)
                   ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
                   RETURNING approval_id""",
                (tenant, plan.approval_id, plan.action_id, plan.tool_name,
                 json.dumps(plan.payload, sort_keys=True), plan.payload_digest,
                 plan.idempotency_key, principal.subject, plan.expires_at),
            ).fetchone()
            if inserted is not None:
                return str(inserted["approval_id"])
            existing = conn.execute(
                """SELECT approval_id, action_id, tool_name, requested_by, payload_digest
                   FROM action_approvals
                   WHERE tenant_id=%s AND idempotency_key=%s""",
                (tenant, plan.idempotency_key),
            ).fetchone()
            if (
                existing is None
                or str(existing["action_id"]) != plan.action_id
                or existing["tool_name"] != plan.tool_name
                or existing["requested_by"] != principal.subject
                or existing["payload_digest"] != plan.payload_digest
            ):
                raise ValueError("approval_idempotency_key_conflict")
            return str(existing["approval_id"])

    def approve(
        self,
        principal: AuthenticatedPrincipal,
        *,
        approval_id: str,
        payload: dict[str, Any],
    ) -> str:
        principal.require("actions:approve")
        tenant = self._tenant(principal.tenant_id)
        digest = _payload_digest(payload)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            conn.execute(
                """UPDATE action_approvals SET status='expired'
                   WHERE tenant_id=%s AND approval_id=%s
                     AND status='pending' AND expires_at <= now()""",
                (tenant, approval_id),
            )
            row = conn.execute(
                """UPDATE action_approvals
                   SET status='approved', approved_by=%s, approved_at=now()
                   WHERE tenant_id=%s AND approval_id=%s AND status='pending'
                     AND expires_at > now() AND payload_digest=%s
                     AND requested_by <> %s
                   RETURNING approval_id""",
                (principal.subject, tenant, approval_id, digest, principal.subject),
            ).fetchone()
            if row is None:
                raise PermissionError("approval_not_approvable_expired_or_payload_mismatch")
            return str(row["approval_id"])

    def consume_to_outbox(
        self,
        principal: AuthenticatedPrincipal,
        *,
        approval_id: str,
        destination: str,
    ) -> str:
        principal.require("actions:execute")
        if destination not in self.allowed_destinations:
            raise PermissionError("outbox_destination_not_allowlisted")
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            conn.execute(
                """UPDATE action_approvals SET status='expired'
                   WHERE tenant_id=%s AND approval_id=%s
                     AND status='approved' AND expires_at <= now()""",
                (tenant, approval_id),
            )
            pending = conn.execute(
                """SELECT tool_name FROM action_approvals
                   WHERE tenant_id=%s AND approval_id=%s FOR UPDATE""",
                (tenant, approval_id),
            ).fetchone()
            if pending is None:
                raise ValueError("approval_not_found")
            self.policy.require_tool_scope(principal, pending["tool_name"])
            row = conn.execute(
                """UPDATE action_approvals
                   SET status='consumed', consumed_at=now()
                   WHERE tenant_id=%s AND approval_id=%s
                     AND status='approved' AND expires_at > now()
                   RETURNING action_id, tool_name, payload, payload_digest, idempotency_key""",
                (tenant, approval_id),
            ).fetchone()
            if row is None:
                raise PermissionError("approval_not_approved_expired_or_consumed")
            command = {
                "tool_name": row["tool_name"],
                "payload": row["payload"],
                "payload_digest": row["payload_digest"],
                "idempotency_key": row["idempotency_key"],
            }
            outbox = conn.execute(
                """INSERT INTO action_execution_outbox
                   (tenant_id, approval_id, action_id, destination, command, created_by)
                   VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                   RETURNING outbox_id""",
                (tenant, approval_id, row["action_id"], destination,
                 json.dumps(command, sort_keys=True), principal.subject),
            ).fetchone()
            return str(outbox["outbox_id"])

    def get_status(
        self,
        principal: AuthenticatedPrincipal,
        *,
        approval_id: str,
    ) -> dict[str, Any]:
        """Return tenant-scoped metadata; expose command payload only to approvers."""
        principal.require("actions:read")
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            conn.execute(
                """UPDATE action_approvals SET status='expired'
                   WHERE tenant_id=%s AND approval_id=%s
                     AND status IN ('pending', 'approved') AND expires_at <= now()""",
                (tenant, approval_id),
            )
            row = conn.execute(
                """SELECT approval_id, action_id, tool_name, status, requested_by,
                          approved_by, created_at, expires_at, approved_at, consumed_at,
                          payload, payload_digest
                   FROM action_approvals
                   WHERE tenant_id=%s AND approval_id=%s""",
                (tenant, approval_id),
            ).fetchone()
        if row is None:
            raise ValueError("approval_not_found")
        result = dict(row)
        if "actions:approve" not in principal.scopes:
            result.pop("payload", None)
        return result
