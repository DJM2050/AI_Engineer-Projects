# Outbox worker operations

## Service boundary

`src/clientops/worker_service.py` provides a supervised polling loop around the
`OutboxDispatcher` and `PostgresOutboxWorker`. Each batch obtains a fresh verified principal
from the injected `PrincipalProvider`, checks `outbox:lease` and `outbox:deliver`, leases a
bounded batch, and dispatches only the CRM/support command pairs allowlisted by the dispatcher.

The service never approves actions and never invokes an unapproved command. Approval consumption
must already have atomically created the durable outbox row. The worker only performs the external
step after that handoff.

## Lifecycle and controls

- Batch size is bounded to 1–100.
- Retry attempts are bounded by the worker configuration.
- Empty queues use an interruptible wait rather than a busy loop.
- A supervisor-provided stop signal ends the loop after the current batch.
- A fresh workload principal is resolved for each batch so a provider can refresh short-lived
  service credentials. Do not use a human user's static access token for a long-running worker.
- Database and connector exceptions are allowed to propagate to the process supervisor; configure
  restart backoff and alerting rather than silently swallowing worker failures.

## Deployment requirements

Before running a worker outside CI:

1. Provide a workload identity-backed `PrincipalProvider` that issues/refreshes a service principal
   scoped only to `outbox:lease` and `outbox:deliver`.
2. Configure the non-owner PostgreSQL role, tenant RLS, migration versions and connection limits.
3. Supply production CRM/support adapters with durable idempotency, TLS, bounded timeouts, managed
   secrets and uncertain-outcome reconciliation. The repository currently includes mock adapters.
4. Run one or more worker replicas with unique worker IDs, graceful SIGTERM handling, bounded
   concurrency and a process supervisor.
5. Monitor queue depth, oldest pending age, lease expiry, retries, dead letters, connector latency,
   lease loss and delivery receipts. Alert on sustained queue growth and dead-letter creation.
6. Define audited dead-letter replay and manual reconciliation procedures before enabling writes.

## Current validation

Unit tests cover per-batch principal refresh, scope enforcement, batch limits, idle waiting and
graceful stop signaling. PostgreSQL 16 integration tests cover concurrent leasing, lease ownership,
retry/dead-letter transitions, uncertain delivery replay, destination filtering and persisted
connector receipts. They use synthetic data and mock connectors; no live SaaS delivery is claimed.
