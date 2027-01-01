# Durable model cost governance

## Data model

Migration 003 adds three tenant-scoped PostgreSQL tables:

- tenant_model_budget_periods: monthly budget limit, committed cost and reserved cost.
- model_budget_reservations: one idempotent reservation per tenant/trace ID, bound to subject and period.
- model_usage_events: append-only record of model, provider, classification, token counts and actual cost.

All tables use forced row-level security and transaction-local tenant context. Usage events reject update
and delete operations.

## Reservation lifecycle

1. Before a provider call, reserve the estimated cost against a monthly period.
2. The reservation transaction locks the tenant budget row and checks committed + reserved + estimated
   cost against the configured limit.
3. Repeated reservation with the same trace ID, subject and amount returns the existing pending
   reservation. A conflicting or already-used trace ID is rejected.
4. After the provider call, settle the reservation with actual ModelUsage. The same transaction moves
   reserved cost to committed cost and appends the usage event.
5. If the provider call fails before usage is incurred, release the reservation.
6. A budget administrator can expire stale pending reservations; the reserved amount is released.
7. If actual cost exceeds the estimate, the event records budget_exceeded and committed spend reflects
   actual cost. The ledger does not pretend to prevent a provider overrun that is only knowable afterward.

## Security and accounting controls

- The reservation is bound to tenant, subject, period and trace ID.
- Model invocation requires model:invoke; stale reservation cleanup requires model:budget:manage.
- Monthly budget period must start on day one.
- Cost is stored as NUMERIC(18,8), not binary floating point.
- Budget row locking serializes concurrent reservations for a tenant/month.
- Usage events are append-only.
- A cross-tenant principal cannot read, settle or release another tenant's reservation.

## Current integration boundary

PostgresModelBudgetStore is implemented and covered by PostgreSQL integration tests. It is not yet
automatically invoked by ModelGateway or ModelBackedRecommender. The API/provider integration must
reserve before provider invocation, settle after success, and release only when no usage was incurred.
The gateway's per-request estimated/actual cost check remains active as a second control.

## Remaining work

- Wire reserve/settle/release into the model invocation lifecycle.
- Add budget administration API and audited limit changes.
- Add daily/monthly reporting and alert thresholds.
- Add concurrency stress tests and settlement-failure recovery.
- Define the approved budget owner and expiry worker operational schedule.
