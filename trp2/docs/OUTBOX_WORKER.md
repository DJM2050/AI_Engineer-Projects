# PostgreSQL outbox worker contract

## Implemented adapter

`src/clientops/postgres_outbox.py` implements tenant-scoped command leasing and state updates.
It does not call external systems. A worker process must use the returned command with the
typed destination adapter and then report the result.

- `lease_batch`: requires `outbox:lease`, uses `FOR UPDATE SKIP LOCKED`, leases a bounded
  batch and increments attempt counts.
- `mark_delivered`: requires `outbox:deliver` and the active lease owner; records delivery
  and clears lease metadata.
- `mark_failed`: requires `outbox:deliver`; schedules bounded retry or moves the command
  to dead-letter after the configured maximum attempts.
- Lease expiry permits another worker to reclaim abandoned work. A worker whose lease expired
  cannot mark the item delivered or failed. Expired leases already at the attempt limit are
  moved to dead-letter instead of being leased for another attempt.

## Delivery semantics

The database outbox provides durable at-least-once delivery attempts, not exactly-once effects.
Every destination adapter must send the persisted idempotency key. If a network timeout occurs
after the downstream system may have accepted the request, reconcile by idempotency key or
external receipt before issuing a new write.

## Required worker controls

- Separate worker identity from API and approval identities.
- Restrict worker tenant context and enforce a destination allowlist at both outbox creation and worker lease boundaries.
- Apply connector-specific rate limits and circuit breakers.
- Redact sensitive command fields from logs.
- Alert on dead-letter growth, lease expiry and repeated downstream failures.
- Provide a controlled replay process with operator audit.
- Do not permit direct execution of commands that lack an approved outbox record.

## Validation status

Unit tests cover constructor, lease input and retry-policy validation. PostgreSQL 16 CI tests cover
concurrent leasing, tenant isolation, lease ownership, successful delivery, dead-letter behavior
and expired final-attempt lease recovery. Crash-after-downstream-acceptance and idempotency
reconciliation remain pending.


## Allowlisted dispatcher

`src/clientops/outbox_dispatcher.py` consumes leased commands and dispatches only the
`crm.account.upsert` → CRM and `support.ticket.create` → support pairs. It recomputes the
canonical payload digest before invoking a connector, validates command shape and support priority,
and uses the persisted idempotency key. Invalid commands are dead-lettered immediately; transient
connector exceptions follow the bounded retry policy.

If a connector succeeds but the lease is lost before delivery is marked, the dispatcher reports
`lease_lost`. A later delivery reuses the same idempotency key, so a connector with durable
idempotency can return its original receipt rather than create a duplicate.

The included CRM and support adapters are in-memory mocks. The dispatcher does not prove delivery
semantics for a real SaaS connector; each production adapter must implement durable idempotency,
timeouts, reconciliation for uncertain outcomes and secret-safe error handling.


## Worker operating model

The dispatcher passes its configured connector set into destination-aware leasing. A CRM-only worker therefore does not lease support tickets and accidentally dead-letter them; each worker consumes only destinations for which it has an adapter. The dispatcher is a library component, not a continuously running service. A production worker
should wrap `dispatch_batch` in a supervised process with:

- a dedicated least-privilege worker identity scoped to one tenant or an explicitly reviewed
  multi-tenant service boundary;
- bounded batch size, lease duration, concurrency and retry delay, with jitter on transient retries;
- graceful shutdown that stops leasing new work and allows in-flight calls to finish within their
  connector timeout;
- metrics for leased, delivered, retried, dead-lettered and lease-lost counts, plus queue age,
  attempt count and connector latency;
- alerts for growing queue age, repeated dead letters, lease churn and connector error rates;
- a restricted dead-letter inspection/replay procedure that preserves the original idempotency key
  and records operator, reason and replay correlation ID.

Do not log raw command payloads, credentials, customer documents or connector responses by default.
Persist only the minimum receipt required for reconciliation. Apply per-destination timeouts and
rate limits in each real connector adapter. The current mock adapters and CI tests do not validate
vendor quotas, network partition behavior, credential rotation or downstream idempotency durability.
