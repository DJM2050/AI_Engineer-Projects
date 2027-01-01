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
3. Low-level repeated reservation with the same trace ID, subject and amount can return the existing
   pending reservation. The budgeted gateway sets `allow_existing_pending=false` and rejects a
   pending trace with `model_budget_trace_id_in_progress` so inference is not repeated.
4. After the provider call, settle the reservation with actual ModelUsage. The same transaction moves
   reserved cost to committed cost and appends the usage event.
5. An adapter may release only when it raises `ModelProviderRejected`, meaning it can confirm no
   billable inference occurred. Ambiguous timeouts, invalid usage and settlement failures keep the
   reservation pending for reconciliation.
6. A budget administrator can expire stale pending reservations after reconciliation; the reserved
   amount is released.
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

`PostgresModelBudgetStore` and `BudgetedModelGateway` are implemented and covered by PostgreSQL
integration tests with an injected mock provider. The wrapper reserves before inference, settles
actual usage and blocks duplicate pending traces. Callers must explicitly use the wrapper; the
`ModelBackedRecommender` is not automatically wrapped. The gateway's per-request estimated/actual
cost check remains active as a second control.

## Remaining work

- Route all recommender and orchestration model calls through the budgeted wrapper.
- Add budget administration API and audited limit changes.
- Add daily/monthly reporting and alert thresholds.
- Add settlement-failure recovery, explicit admin reconciliation of uncertain provider outcomes and concurrency stress tests.
- Define the approved budget owner and expiry worker operational schedule.
