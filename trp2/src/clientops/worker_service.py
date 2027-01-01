"""Supervised polling loop for the durable outbox dispatcher."""
from __future__ import annotations

from dataclasses import dataclass
from threading import Event
from typing import Protocol

from clientops.identity import AuthenticatedPrincipal, PrincipalProvider
from clientops.outbox_dispatcher import DispatchSummary, OutboxDispatcher
from clientops.postgres_outbox import PostgresOutboxWorker


class StopSignal(Protocol):
    def is_set(self) -> bool: ...
    def wait(self, timeout: float | None = None) -> bool: ...


@dataclass(frozen=True)
class WorkerRunTotals:
    batches: int
    leased: int
    delivered: int
    retried: int
    dead_lettered: int
    lease_lost: int


class OutboxWorkerService:
    """Run bounded dispatcher batches until a supervisor requests graceful shutdown.

    The service receives an already verified workload principal. It does not create credentials,
    start external connectors or bypass the dispatcher's allowlist and approval checks.
    """

    def __init__(
        self,
        worker: PostgresOutboxWorker,
        dispatcher: OutboxDispatcher,
        principal_provider: PrincipalProvider,
        *,
        worker_id: str,
        batch_size: int = 10,
        max_attempts: int = 5,
        poll_interval: float = 2.0,
    ) -> None:
        if not worker_id.strip():
            raise ValueError("worker_id_required")
        if not 1 <= batch_size <= 100 or max_attempts < 1:
            raise ValueError("invalid_worker_batch_or_attempt_limit")
        if poll_interval <= 0:
            raise ValueError("worker_poll_interval_must_be_positive")
        self.worker = worker
        self.dispatcher = dispatcher
        self.principal_provider = principal_provider
        self.worker_id = worker_id
        self.batch_size = batch_size
        self.max_attempts = max_attempts
        self.poll_interval = poll_interval

    def run_once(self) -> DispatchSummary:
        principal = self.principal_provider.current_principal()
        principal.require("outbox:lease")
        principal.require("outbox:deliver")
        return self.dispatcher.dispatch_batch(
            self.worker,
            principal,
            worker_id=self.worker_id,
            batch_size=self.batch_size,
            max_attempts=self.max_attempts,
        )

    def run_forever(self, stop_signal: StopSignal | Event) -> WorkerRunTotals:
        batches = leased = delivered = retried = dead_lettered = lease_lost = 0
        while not stop_signal.is_set():
            summary = self.run_once()
            batches += 1
            leased += summary.leased
            delivered += summary.delivered
            retried += summary.retried
            dead_lettered += summary.dead_lettered
            lease_lost += summary.lease_lost
            if summary.leased == 0:
                stop_signal.wait(self.poll_interval)
        return WorkerRunTotals(
            batches=batches,
            leased=leased,
            delivered=delivered,
            retried=retried,
            dead_lettered=dead_lettered,
            lease_lost=lease_lost,
        )
