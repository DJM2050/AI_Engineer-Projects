"""Allowlisted outbox command dispatcher for typed CRM and support adapters."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import timedelta
from typing import Any

from clientops.connectors import ConnectorReceipt, CRMPort, SupportPort
from clientops.identity import AuthenticatedPrincipal
from clientops.postgres_outbox import OutboxCommand, PostgresOutboxWorker


class InvalidOutboxCommand(ValueError):
    """A persisted command fails schema, digest or destination validation."""


@dataclass(frozen=True)
class DispatchSummary:
    leased: int
    delivered: int
    retried: int
    dead_lettered: int
    lease_lost: int


class OutboxDispatcher:
    """Dispatch only approved, digest-verified commands to fixed connector ports."""

    def __init__(
        self,
        *,
        crm: CRMPort | None = None,
        support: SupportPort | None = None,
    ) -> None:
        self.connectors = {
            "crm": crm,
            "support": support,
        }

    @staticmethod
    def _digest(payload: dict[str, Any]) -> str:
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _dispatch(self, item: OutboxCommand) -> ConnectorReceipt:
        command = item.command
        payload = command.get("payload")
        idempotency_key = command.get("idempotency_key")
        tool_name = command.get("tool_name")
        if not isinstance(payload, dict) or not isinstance(idempotency_key, str):
            raise InvalidOutboxCommand("invalid_command_payload_or_idempotency")
        if not idempotency_key.strip() or command.get("payload_digest") != self._digest(payload):
            raise InvalidOutboxCommand("payload_digest_or_idempotency_mismatch")
        connector = self.connectors.get(item.destination)
        if connector is None:
            raise InvalidOutboxCommand("destination_adapter_not_configured")

        if item.destination == "crm" and tool_name == "crm.account.upsert":
            account_ref = payload.get("account_ref")
            fields = payload.get("fields")
            if fields is None:
                fields = {key: value for key, value in payload.items() if key != "account_ref"}
            if not isinstance(account_ref, str) or not account_ref.strip() or not isinstance(fields, dict):
                raise InvalidOutboxCommand("invalid_crm_account_command")
            try:
                receipt = connector.upsert_account(account_ref, fields, idempotency_key)
            except ValueError as exc:
                raise InvalidOutboxCommand("connector_rejected_command") from exc
        elif item.destination == "support" and tool_name == "support.ticket.create":
            account_ref = payload.get("account_ref") or payload.get("case_ref")
            summary = payload.get("summary") or payload.get("subject")
            priority = payload.get("priority")
            if not all(isinstance(value, str) and value.strip()
                       for value in (account_ref, summary, priority)):
                raise InvalidOutboxCommand("invalid_support_ticket_command")
            if priority not in {"low", "normal", "high", "urgent"}:
                raise InvalidOutboxCommand("unsupported_support_priority")
            try:
                receipt = connector.create_ticket(
                    account_ref, summary, priority, idempotency_key,
                )
            except ValueError as exc:
                raise InvalidOutboxCommand("connector_rejected_command") from exc
        else:
            raise InvalidOutboxCommand("tool_destination_pair_not_allowlisted")
        if not receipt.external_id.strip():
            raise RuntimeError("connector_returned_empty_receipt")
        return receipt

    def dispatch_batch(
        self,
        worker: PostgresOutboxWorker,
        principal: AuthenticatedPrincipal,
        *,
        worker_id: str,
        batch_size: int = 10,
        max_attempts: int = 5,
        retry_delay: timedelta = timedelta(seconds=30),
    ) -> DispatchSummary:
        supported_destinations = frozenset(
            destination for destination, connector in self.connectors.items()
            if connector is not None
        )
        if not supported_destinations:
            raise ValueError("no_outbox_connector_configured")
        items = worker.lease_batch(
            principal, worker_id=worker_id, batch_size=batch_size,
            max_attempts=max_attempts, destinations=supported_destinations,
        )
        delivered = retried = dead_lettered = lease_lost = 0
        for item in items:
            try:
                receipt = self._dispatch(item)
            except InvalidOutboxCommand:
                try:
                    status = worker.mark_failed(
                        principal, worker_id=worker_id, outbox_id=item.outbox_id,
                        error="invalid_outbox_command", max_attempts=item.attempts,
                        retry_delay=timedelta(0),
                    )
                except PermissionError:
                    lease_lost += 1
                    continue
                if status == "dead_letter":
                    dead_lettered += 1
                else:
                    retried += 1
                continue
            except (TimeoutError, ConnectionError, OSError, RuntimeError):
                try:
                    status = worker.mark_failed(
                        principal, worker_id=worker_id, outbox_id=item.outbox_id,
                        error="connector_failure", max_attempts=max_attempts,
                        retry_delay=retry_delay,
                    )
                except PermissionError:
                    lease_lost += 1
                    continue
                if status == "dead_letter":
                    dead_lettered += 1
                else:
                    retried += 1
                continue
            if worker.mark_delivered(
                principal, worker_id=worker_id, outbox_id=item.outbox_id,
                receipt=asdict(receipt),
            ):
                delivered += 1
            else:
                lease_lost += 1
        return DispatchSummary(
            leased=len(items),
            delivered=delivered,
            retried=retried,
            dead_lettered=dead_lettered,
            lease_lost=lease_lost,
        )
