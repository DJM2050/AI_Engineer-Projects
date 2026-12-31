# Durable approval ledger — PostgreSQL migration

## Scope

Migration `002_action_approvals.sql` introduces a durable approval ledger for write and
sensitive actions. It complements the in-memory `ActionRuntime`; it does not silently
replace or automatically wire that runtime into the FastAPI API.

## Data and invariants

- Approval records are tenant-scoped and protected by forced PostgreSQL row-level security.
- The tool name, tenant, action ID, canonical JSON payload, SHA-256 digest, requester,
  idempotency key, creation time and expiry are immutable after proposal.
- The requester cannot approve their own action.
- Allowed transitions are pending → approved/rejected/expired and approved → consumed/expired.
- An approval cannot be consumed after expiry or more than once.
- The database trigger rejects mutation of payload-binding fields and invalid state transitions.

## Atomic execution handoff

A production adapter should consume an approval with a conditional
`UPDATE ... WHERE status = 'approved' AND expires_at > now() RETURNING ...`
inside a transaction, then insert the corresponding integration-outbox command in that
same transaction. If the update returns no row, no connector call is allowed. The outbox
worker then invokes the destination using the persisted idempotency key and reconciles
ambiguous outcomes.

## Security and deployment requirements

1. Apply migrations using a dedicated migration role.
2. Run the application with a non-owner role without `BYPASSRLS`.
3. Set verified tenant context with transaction-local `set_config('app.tenant_id', ..., true)`
   on every database transaction.
4. Derive tenant membership from a verified identity provider; never trust a tenant header.
5. Test two-tenant isolation, missing tenant context, role bypass resistance, concurrent
   approval consumption and invalid transition rejection against PostgreSQL 15+.
6. Keep the in-memory runtime for unit tests only until the durable repository adapter and
   integration tests are implemented.

## Validation status

The SQL is committed as a reference migration but has not been applied to a live database.
RLS behavior, trigger behavior and concurrency semantics remain unverified until the
PostgreSQL integration suite runs in CI against a real PostgreSQL service.
