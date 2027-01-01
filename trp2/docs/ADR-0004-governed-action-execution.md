# ADR-0004: Governed action execution and transactional outbox

- **Status:** Accepted for the reference implementation
- **Date:** 2027-01-01
- **Decision owners:** ClientOps architecture (reference project)

## Context

ClientOps recommendations may lead to CRM or ticketing writes. Model-generated tool arguments
must not be treated as authorization, and an approval must not be reusable with a changed payload,
different tenant or different requester. The system also needs durable delivery after an approved
action is accepted, without duplicating downstream side effects after timeouts or worker restarts.

## Decision

1. Keep a default-deny tool policy with tool-specific scopes, risk classes and execution budgets.
2. Bind every write proposal to tenant, requester, tool, canonical payload digest, idempotency key
   and expiry.
3. Require a different same-tenant approver with `actions:approve`.
4. Recheck `actions:execute` and the tool-specific scope at the execution boundary.
5. In PostgreSQL, atomically consume an approved action and insert a tenant-scoped execution-outbox
   command in one transaction.
6. Lease outbox commands using `FOR UPDATE SKIP LOCKED`; enforce lease ownership, expiry,
   bounded attempts and dead-letter handling.
7. Lease only destinations for which the worker has configured adapters; unsupported work remains
   pending for the appropriate worker rather than being dead-lettered by an unrelated worker.
8. Require destination adapters to use the persisted idempotency key and reconcile uncertain
   downstream outcomes before retrying; persist a minimal external receipt on successful delivery.
9. Keep the in-memory runtime for deterministic unit tests and local demos only.

## Alternatives considered

- **Direct model-to-connector calls:** rejected because model output cannot authorize writes and
  direct calls make audit, replay and tenant isolation difficult.
- **Approval flag without payload binding:** rejected because a modified command could reuse an
  approval.
- **Synchronous connector call inside the approval HTTP request:** rejected because downstream
  latency and partial failures would couple the client response to external systems.
- **In-memory approval/outbox state for production:** rejected because restart, concurrency and
  multi-replica behavior cannot be made durable.
- **At-most-once fire-and-forget delivery:** rejected because failures can silently lose work.
  The selected design uses durable at-least-once attempts plus downstream idempotency.

## Consequences

### Positive

- Approval is explicit and bound to the exact action.
- Cross-tenant access is blocked by RLS in the PostgreSQL design.
- Concurrent workers can lease separate commands without double leasing.
- Retry and dead-letter state is durable and observable.
- Destination-aware leasing prevents a partially configured worker from consuming another
  connector's commands.
- Minimal external receipts support audit and reconciliation.
- Model orchestration cannot bypass the tool policy by calling connectors directly.

### Costs and limitations

- Requires PostgreSQL, migrations, trusted identity integration and a separately operated worker.
- Delivery is at-least-once; exactly-once external effects depend on destination idempotency and
  reconciliation support.
- Current integration tests validate a PostgreSQL 16 CI service but do not replace a production
  security review, load test or recovery rehearsal.
- OIDC/JWT verification and tenant membership resolution are still external integration gates.

## Validation evidence

The GitHub Actions pipeline runs Ruff and pytest with a PostgreSQL 16 service. Integration tests
exercise approval persistence, cross-tenant denial, atomic outbox handoff, concurrent outbox leasing,
lease ownership, successful delivery and dead-letter behavior. Production acceptance still requires concurrent approval-consumption, transaction fault-injection,
crash-after-downstream-acceptance and downstream idempotency-reconciliation tests.
