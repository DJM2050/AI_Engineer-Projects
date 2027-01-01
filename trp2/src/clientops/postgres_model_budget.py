"""Durable tenant-scoped model budget reservation and usage settlement."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from uuid import UUID

from clientops.identity import AuthenticatedPrincipal
from clientops.model_gateway import DataClassification, ModelUsage

_MONEY_QUANTUM = Decimal("0.00000001")


def _money(value: Decimal | float) -> Decimal:
    try:
        result = Decimal(str(value)).quantize(_MONEY_QUANTUM)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("invalid_usd_amount") from exc
    if not result.is_finite() or result < 0:
        raise ValueError("invalid_usd_amount")
    return result


class PostgresModelBudgetStore:
    """Reserve monthly tenant budget before provider calls; settle or release afterward."""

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

    def configure_budget(
        self,
        principal: AuthenticatedPrincipal,
        *,
        period_start: date,
        budget_limit_usd: Decimal | float,
    ) -> Decimal:
        """Provision or adjust a monthly limit; invocation principals cannot set limits."""
        principal.require("model:budget:manage")
        tenant = self._tenant(principal.tenant_id)
        budget_limit = _money(budget_limit_usd)
        if period_start.day != 1:
            raise ValueError("invalid_model_budget_period")
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            row = conn.execute(
                """INSERT INTO tenant_model_budget_periods
                   (tenant_id, period_start, budget_limit_usd)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (tenant_id, period_start) DO UPDATE
                   SET budget_limit_usd=EXCLUDED.budget_limit_usd, updated_at=now()
                   WHERE tenant_model_budget_periods.committed_cost_usd
                         + tenant_model_budget_periods.reserved_cost_usd
                         <= EXCLUDED.budget_limit_usd
                   RETURNING budget_limit_usd""",
                (tenant, period_start, budget_limit),
            ).fetchone()
            if row is None:
                raise ValueError("model_budget_limit_below_committed_and_reserved")
            return row["budget_limit_usd"]

    def reserve(
        self,
        principal: AuthenticatedPrincipal,
        *,
        trace_id: str,
        period_start: date,
        estimated_cost_usd: Decimal | float,
        ttl: timedelta = timedelta(minutes=10),
        allow_existing_pending: bool = True,
    ) -> str:
        principal.require("model:invoke")
        tenant = self._tenant(principal.tenant_id)
        estimated_cost = _money(estimated_cost_usd)
        if (
            not trace_id.strip() or period_start.day != 1
            or estimated_cost <= 0 or ttl.total_seconds() <= 0
        ):
            raise ValueError("invalid_model_budget_reservation")
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            budget = conn.execute(
                """SELECT budget_limit_usd, committed_cost_usd, reserved_cost_usd
                   FROM tenant_model_budget_periods
                   WHERE tenant_id=%s AND period_start=%s FOR UPDATE""",
                (tenant, period_start),
            ).fetchone()
            if budget is None:
                raise PermissionError("tenant_model_budget_not_configured")
            budget_limit = budget["budget_limit_usd"]
            existing = conn.execute(
                """SELECT reservation_id, subject_id, reserved_cost_usd, status, period_start
                   FROM model_budget_reservations
                   WHERE tenant_id=%s AND trace_id=%s""",
                (tenant, trace_id),
            ).fetchone()
            if existing is not None:
                if (
                    existing["subject_id"] != principal.subject
                    or existing["reserved_cost_usd"] != estimated_cost
                    or existing["period_start"] != period_start
                ):
                    raise ValueError("model_budget_trace_id_conflict")
                if existing["status"] != "pending":
                    raise ValueError("model_budget_trace_id_already_used")
                if not allow_existing_pending:
                    raise PermissionError("model_budget_trace_id_in_progress")
                return str(existing["reservation_id"])
            if (
                budget["committed_cost_usd"] + budget["reserved_cost_usd"] + estimated_cost
                > budget_limit
            ):
                raise PermissionError("tenant_model_budget_exceeded")
            row = conn.execute(
                """INSERT INTO model_budget_reservations
                   (tenant_id, period_start, trace_id, subject_id,
                    reserved_cost_usd, expires_at)
                   VALUES (%s, %s, %s, %s, %s, now() + %s)
                   RETURNING reservation_id""",
                (tenant, period_start, trace_id, principal.subject, estimated_cost, ttl),
            ).fetchone()
            conn.execute(
                """UPDATE tenant_model_budget_periods
                   SET reserved_cost_usd=reserved_cost_usd + %s, updated_at=now()
                   WHERE tenant_id=%s AND period_start=%s""",
                (estimated_cost, tenant, period_start),
            )
            return str(row["reservation_id"])


    def mark_inference_started(
        self,
        principal: AuthenticatedPrincipal,
        *,
        reservation_id: str,
    ) -> None:
        """Mark the reservation before crossing the provider boundary.

        In-flight reservations are never auto-expired: a process crash or timeout may have
        occurred after the provider accepted a billable request.
        """
        principal.require("model:invoke")
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            row = conn.execute(
                """UPDATE model_budget_reservations
                   SET status='in_flight'
                   WHERE tenant_id=%s AND reservation_id=%s
                     AND subject_id=%s AND status='pending' AND expires_at > now()
                   RETURNING reservation_id""",
                (tenant, reservation_id, principal.subject),
            ).fetchone()
            if row is None:
                raise PermissionError("model_budget_reservation_not_startable")

    def settle(
        self,
        principal: AuthenticatedPrincipal,
        *,
        reservation_id: str,
        usage: ModelUsage,
        classification: DataClassification,
        admin_override: bool = False,
    ) -> str:
        principal.require("model:budget:manage" if admin_override else "model:invoke")
        tenant = self._tenant(principal.tenant_id)
        actual_cost = _money(usage.cost_usd)
        if (
            not usage.trace_id.strip() or not usage.model_name.strip()
            or not usage.provider_name.strip()
            or usage.input_tokens < 0 or usage.output_tokens < 0
        ):
            raise ValueError("invalid_model_usage_record")
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            metadata = conn.execute(
                """SELECT period_start FROM model_budget_reservations
                   WHERE tenant_id=%s AND reservation_id=%s""",
                (tenant, reservation_id),
            ).fetchone()
            if metadata is None:
                raise ValueError("model_budget_reservation_not_found")
            budget = conn.execute(
                """SELECT period_start FROM tenant_model_budget_periods
                   WHERE tenant_id=%s AND period_start=%s FOR UPDATE""",
                (tenant, metadata["period_start"]),
            ).fetchone()
            if budget is None:
                raise ValueError("model_budget_period_not_found")
            reservation = conn.execute(
                """SELECT period_start, trace_id, subject_id, reserved_cost_usd, status
                   FROM model_budget_reservations
                   WHERE tenant_id=%s AND reservation_id=%s FOR UPDATE""",
                (tenant, reservation_id),
            ).fetchone()
            if reservation is None:
                raise ValueError("model_budget_reservation_not_found")
            if (
                (not admin_override and reservation["subject_id"] != principal.subject)
                or reservation["trace_id"] != usage.trace_id
            ):
                raise PermissionError("model_budget_reservation_principal_mismatch")
            if reservation["status"] not in {"pending", "in_flight"}:
                raise PermissionError("model_budget_reservation_not_pending")
            budget_exceeded = (
                usage.budget_exceeded or actual_cost > reservation["reserved_cost_usd"]
            )
            conn.execute(
                """UPDATE model_budget_reservations
                   SET status='settled', actual_cost_usd=%s, settled_at=now()
                   WHERE tenant_id=%s AND reservation_id=%s""",
                (actual_cost, tenant, reservation_id),
            )
            conn.execute(
                """UPDATE tenant_model_budget_periods
                   SET reserved_cost_usd=reserved_cost_usd - %s,
                       committed_cost_usd=committed_cost_usd + %s,
                       updated_at=now()
                   WHERE tenant_id=%s AND period_start=%s""",
                (
                    reservation["reserved_cost_usd"], actual_cost,
                    tenant, reservation["period_start"],
                ),
            )
            row = conn.execute(
                """INSERT INTO model_usage_events
                   (tenant_id, reservation_id, trace_id, subject_id, model_name,
                    provider_name, data_classification, input_tokens, output_tokens,
                    cost_usd, budget_exceeded)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   RETURNING usage_id""",
                (
                    tenant, reservation_id, usage.trace_id, reservation["subject_id"],
                    usage.model_name, usage.provider_name, classification.value,
                    usage.input_tokens, usage.output_tokens, actual_cost, budget_exceeded,
                ),
            ).fetchone()
            return str(row["usage_id"])

    def release(
        self,
        principal: AuthenticatedPrincipal,
        *,
        reservation_id: str,
        admin_override: bool = False,
        confirmed_not_billable: bool = False,
    ) -> bool:
        principal.require("model:budget:manage" if admin_override else "model:invoke")
        tenant = self._tenant(principal.tenant_id)
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            metadata = conn.execute(
                """SELECT period_start FROM model_budget_reservations
                   WHERE tenant_id=%s AND reservation_id=%s""",
                (tenant, reservation_id),
            ).fetchone()
            if metadata is None:
                return False
            budget = conn.execute(
                """SELECT period_start FROM tenant_model_budget_periods
                   WHERE tenant_id=%s AND period_start=%s FOR UPDATE""",
                (tenant, metadata["period_start"]),
            ).fetchone()
            if budget is None:
                raise ValueError("model_budget_period_not_found")
            reservation = conn.execute(
                """SELECT period_start, subject_id, reserved_cost_usd, status
                   FROM model_budget_reservations
                   WHERE tenant_id=%s AND reservation_id=%s FOR UPDATE""",
                (tenant, reservation_id),
            ).fetchone()
            if reservation is None:
                return False
            if not admin_override and reservation["subject_id"] != principal.subject:
                raise PermissionError("model_budget_reservation_principal_mismatch")
            if reservation["status"] == "in_flight" and not (
                admin_override or confirmed_not_billable
            ):
                raise PermissionError("in_flight_reservation_requires_reconciliation")
            if reservation["status"] not in {"pending", "in_flight"}:
                return False
            conn.execute(
                """UPDATE model_budget_reservations
                   SET status='released' WHERE tenant_id=%s AND reservation_id=%s""",
                (tenant, reservation_id),
            )
            conn.execute(
                """UPDATE tenant_model_budget_periods
                   SET reserved_cost_usd=reserved_cost_usd - %s, updated_at=now()
                   WHERE tenant_id=%s AND period_start=%s""",
                (
                    reservation["reserved_cost_usd"], tenant,
                    reservation["period_start"],
                ),
            )
            return True

    def expire_stale(
        self,
        principal: AuthenticatedPrincipal,
        *,
        period_start: date,
    ) -> Decimal:
        """Expire abandoned reservations; restricted to budget administrators."""
        principal.require("model:budget:manage")
        tenant = self._tenant(principal.tenant_id)
        if period_start.day != 1:
            raise ValueError("invalid_model_budget_period")
        with self._connect() as conn, conn.transaction():
            conn.execute("SELECT set_config(%s, %s, true)", ("app.tenant_id", tenant))
            budget = conn.execute(
                """SELECT reserved_cost_usd FROM tenant_model_budget_periods
                   WHERE tenant_id=%s AND period_start=%s FOR UPDATE""",
                (tenant, period_start),
            ).fetchone()
            if budget is None:
                return Decimal(0)
            expired = conn.execute(
                """UPDATE model_budget_reservations
                   SET status='expired'
                   WHERE tenant_id=%s AND period_start=%s
                     AND status='pending' AND expires_at <= now()
                   RETURNING reserved_cost_usd""",
                (tenant, period_start),
            ).fetchall()
            expired_total = sum(
                (row["reserved_cost_usd"] for row in expired), Decimal(0)
            )
            if expired_total:
                conn.execute(
                    """UPDATE tenant_model_budget_periods
                       SET reserved_cost_usd=reserved_cost_usd - %s, updated_at=now()
                       WHERE tenant_id=%s AND period_start=%s""",
                    (expired_total, tenant, period_start),
                )
            return expired_total


    def reconcile_pending(
        self,
        principal: AuthenticatedPrincipal,
        *,
        reservation_id: str,
        usage: ModelUsage | None = None,
        classification: DataClassification | None = None,
    ) -> str:
        """Resolve an ambiguous pending reservation after provider-side reconciliation.

        Supply actual usage to settle a confirmed billable call. Omit usage only when the provider
        confirms that no billable inference occurred and the reservation can be released.
        """
        principal.require("model:budget:manage")
        if usage is None:
            if self.release(principal, reservation_id=reservation_id, admin_override=True):
                return "released"
            raise PermissionError("model_budget_reservation_not_pending")
        if classification is None:
            raise ValueError("usage_classification_required_for_reconciliation")
        return self.settle(
            principal,
            reservation_id=reservation_id,
            usage=usage,
            classification=classification,
            admin_override=True,
        )
