# PostgreSQL approval adapter

## Implementation

`src/clientops/postgres_approvals.py` provides a psycopg 3 adapter for the durable approval
ledger and action execution outbox introduced by migration 002.

- `persist_plan` validates the plan against the verified requester and tool scope, then persists
  the exact payload and digest with tenant-scoped idempotency.
- `approve` requires `actions:approve` and atomically changes a pending record to approved only
  when the payload digest matches, the record has not expired, and the approver is not the requester.
- `consume_to_outbox` requires `actions:execute` plus the tool-specific scope, checks an explicit
  destination allowlist, consumes the approval and inserts the immutable command into the outbox
  in one database transaction.

The PostgreSQL outbox leasing adapter is implemented separately in `postgres_outbox.py`. It leases and records commands but does not invoke external connectors. A delivery process must call the approved destination adapter and report the result.

## Runtime requirements

- Install `clientops-intelligence[postgres]`.
- Apply migrations 001 and 002 in order.
- Use a non-owner database role without `BYPASSRLS`.
- Set tenant context transaction-locally for every operation.
- Provision the tenant and active membership through a separate trusted administrative path.
- Supply only an authenticated principal whose token and tenant membership have been verified.

## Failure semantics

A failed outbox insert rolls back the transaction, including approval consumption. A successful
transaction guarantees that the approval is consumed and a durable command exists together.
The worker must use the persisted idempotency key, lease rows with concurrency-safe locking,
and reconcile uncertain downstream outcomes before retrying.

## Validation status

Unit tests cover payload canonicalization, principal binding and destination allowlisting. A CI PostgreSQL 16 service now exercises the approval-to-outbox lifecycle and tenant isolation. Concurrent approval-consumption, transaction fault-injection and downstream idempotency-reconciliation tests remain required before production use. CI also verifies that an expired lease at the configured attempt limit moves to dead-letter.
