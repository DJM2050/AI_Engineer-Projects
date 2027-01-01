# Monthly model budget enforcement

## Invocation path

`src/clientops/budgeted_model_gateway.py` wraps the provider-neutral `ModelGateway` with
`PostgresModelBudgetStore`:

1. Verify the principal, tenant and subject; run route, data-classification, context and estimated
   cost preflight checks before touching the provider.
2. Derive the current UTC month on the server and reserve the estimated cost against the tenant's
   admin-provisioned monthly limit.
3. Transition the reservation from `pending` to `in_flight` immediately before crossing the provider boundary.
4. Invoke the configured provider only after the in-flight transition succeeds.
5. Settle the reservation using provider-reported token usage and calculated actual cost. The
   append-only usage event records classification, model/provider, token counts and any budget
   overrun.

The caller cannot supply or raise the tenant's monthly limit. A separate principal with
`model:budget:manage` provisions the limit using `configure_budget`.

## Idempotency and uncertain outcomes

The wrapper sets `allow_existing_pending=False`. A repeated trace ID with a pending reservation
is rejected with `model_budget_trace_id_in_progress`, preventing a retry from invoking the model
twice while the first provider outcome is unresolved. Settled, released or expired trace IDs cannot
be reused.

Provider adapters may raise `ModelProviderRejected` only when they can confirm that the request
was rejected before billable inference; that path releases the in-flight reservation with an
explicit non-billable confirmation. Timeouts, connection losses, malformed usage and other
ambiguous outcomes leave the reservation in the durable `in_flight` state. Settlement
failures also leave it pending. These cases remain pending until a budget administrator uses `reconcile_pending` to settle verified
provider usage or release a reservation after confirming no billable inference occurred. Do not
automatically release an uncertain provider charge.

## Cost model and controls

The estimate uses the configured per-million input/output rates and the requested input/output
token ceilings. The provider-reported usage is then priced using the same route. If actual cost
exceeds the estimate or request ceiling, the usage event records `budget_exceeded`; the system
does not discard actual spend to make the ledger appear within budget.

The budget period is calculated from an injected timezone-aware clock in UTC. Routes with a zero
estimated monetary cost are rejected by the budgeted wrapper because the current reservation
schema requires a positive reservation amount.

## Validation and deployment status

Unit tests cover reservation-before-inference, budget denial, definite provider rejection,
ambiguous timeout behavior, duplicate pending trace rejection and principal binding. PostgreSQL 16
CI integration exercises a mock provider through the real monthly budget store and verifies
reservation settlement, append-only usage accounting and administrator reconciliation of pending
reservations.

No live external model provider is configured. Production adapters must classify provider errors
correctly, protect prompts and responses, enforce provider timeouts, and support reconciliation of
uncertain billing outcomes before production use.
