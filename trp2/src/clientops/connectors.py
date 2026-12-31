"""Typed connector ports and deterministic mock B2B system adapters."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ConnectorReceipt:
    external_id: str
    created: bool
    system: str


class CRMPort(Protocol):
    def upsert_account(self, account_ref: str, fields: dict[str, Any], idempotency_key: str) -> ConnectorReceipt: ...


class SupportPort(Protocol):
    def create_ticket(self, account_ref: str, summary: str, priority: str, idempotency_key: str) -> ConnectorReceipt: ...


class MockCRM:
    """In-memory CRM adapter for synthetic demos; no network access or persistence."""

    def __init__(self) -> None:
        self.accounts: dict[str, dict[str, Any]] = {}
        self.commands: dict[str, tuple[str, dict[str, Any]]] = {}

    def upsert_account(self, account_ref: str, fields: dict[str, Any], idempotency_key: str) -> ConnectorReceipt:
        if not account_ref.strip() or not idempotency_key.strip():
            raise ValueError("account_ref_and_idempotency_key_required")
        normalized_fields = dict(fields)
        command = ("upsert_account", {"account_ref": account_ref, "fields": normalized_fields})
        previous = self.commands.get(idempotency_key)
        if previous is not None and previous != command:
            raise ValueError("connector_idempotency_key_reused")
        if previous is not None:
            return ConnectorReceipt(account_ref, False, "mock_crm")
        self.commands[idempotency_key] = command
        self.accounts[account_ref] = normalized_fields
        return ConnectorReceipt(account_ref, True, "mock_crm")


class MockSupport:
    """In-memory ticketing adapter with deterministic idempotency behavior."""

    def __init__(self) -> None:
        self.tickets: dict[str, dict[str, str]] = {}
        self.commands: dict[str, tuple[str, str, str, str]] = {}
        self._next_id = 1

    def create_ticket(self, account_ref: str, summary: str, priority: str, idempotency_key: str) -> ConnectorReceipt:
        if not all(value.strip() for value in (account_ref, summary, priority, idempotency_key)):
            raise ValueError("ticket_fields_and_idempotency_key_required")
        if priority not in {"low", "normal", "high", "urgent"}:
            raise ValueError("unsupported_ticket_priority")
        command = ("create_ticket", account_ref, summary, priority)
        previous = self.commands.get(idempotency_key)
        if previous is not None and previous != command:
            raise ValueError("connector_idempotency_key_reused")
        if previous is not None:
            ticket_id = next(
                key for key, value in self.tickets.items()
                if value["idempotency_key"] == idempotency_key
            )
            return ConnectorReceipt(ticket_id, False, "mock_support")
        ticket_id = f"MOCK-{self._next_id:05d}"
        self._next_id += 1
        self.commands[idempotency_key] = command
        self.tickets[ticket_id] = {
            "account_ref": account_ref, "summary": summary, "priority": priority,
            "idempotency_key": idempotency_key,
        }
        return ConnectorReceipt(ticket_id, True, "mock_support")
