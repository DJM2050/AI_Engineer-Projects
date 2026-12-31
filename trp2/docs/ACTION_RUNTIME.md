# Action runtime and approval lifecycle

## Purpose

The action runtime coordinates policy-gated write proposals. It does not plan autonomously,
authenticate tokens, persist approvals, or call a vendor API by itself. Tool policy remains
the authoritative allowlist and scope gate.

## Lifecycle

1. A trusted principal submits a tool name, structured payload, idempotency key and execution budget.
2. The runtime asks the default-deny tool policy to evaluate the tool and scope.
3. A write/sensitive tool produces a proposal with a canonical SHA-256 payload digest, tenant,
   requester, idempotency key and expiry.
4. An approver with `actions:approve` in the same tenant approves the exact payload.
5. An executor with `actions:execute` and the tool-specific scope in the same tenant executes the approved payload; both scopes are rechecked at execution.
6. The approval is consumed before the adapter call. Replays are rejected.

## Security invariants

- Unknown tools and missing scopes are denied by the policy layer.
- The approval is bound to the tenant, tool, canonical payload digest and expiry.
- Cross-tenant approval and execution are rejected.\n- The requester cannot approve their own action (separation of duties).
- A modified payload cannot reuse an approval.
- An approval is one-time; a second execution attempt is rejected.
- The executor receives the stored approved payload, not a caller-supplied replacement.
- The runtime has no direct network access and uses an injected executor/adapter boundary.

## Important limitations

The approval ledger is in-memory and disappears on process restart. It is a reference
implementation for deterministic tests and a local demo, not a production approval service.
A production implementation must use durable transactional storage, atomic state transitions,
authenticated approver identity, separation-of-duties policy, immutable audit events, concurrency
controls, revocation, notification, and reconciliation for ambiguous downstream outcomes.

Consumption occurs before the adapter call to prevent replay. If an adapter call fails or times
out after the side effect may have occurred, do not simply issue a fresh command. Reconcile using
the downstream idempotency key and a durable execution record.

## Test coverage

The automated tests cover successful one-time execution, replay rejection, payload tampering,
cross-tenant approval denial, expiry and missing execution scope. Production acceptance additionally
requires concurrent approval/consumption tests and integration tests against durable storage.
