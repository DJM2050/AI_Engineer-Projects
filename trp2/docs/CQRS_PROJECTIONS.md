# CQRS case projections

## Purpose

The append-only `case_events` table is the audit/source-of-truth stream. The
`case_projection` table is a rebuildable read model for case-oriented queries. The
PostgreSQL projector applies the existing domain replay function rather than maintaining
a second, potentially divergent state-transition implementation.

## Processing contract

1. The caller supplies a trusted principal and case identifier.
2. The projector checks the `cases:project` scope and validates the tenant UUID.
3. The transaction sets tenant context with transaction-local `app.tenant_id`.
4. It reads that tenant's case events in database sequence order.
5. The domain replay function validates the lifecycle and derives the current state.
6. The projection is upserted in the same transaction with the highest event sequence.
7. Read access is separately gated by `cases:read` and the same tenant RLS boundary.

A projection rebuild is repeatable: the same event stream produces the same state. The
upsert guard prevents a stale projector snapshot from overwriting a projection that has
already advanced further. The event log is never modified.

## Current implementation boundary

The reference projector rebuilds the complete event stream for one case on each call.
This is appropriate for the small synthetic capstone and recovery/rebuild workflows, not
for unbounded event histories or high-throughput production workloads. A production
consumer should use a durable per-tenant/per-partition checkpoint, process ordered event
ranges, apply incremental reducers, and commit the projection update and checkpoint
atomically. It must also define poison-event handling, replay controls, lag monitoring,
schema-version compatibility and backfill throttling.

The current integration test applies the PostgreSQL migrations, uses a non-owner runtime
role, exercises tenant RLS, appends events, rebuilds the projection after a state change,
and verifies that another tenant cannot read the result. This does not constitute a
production load, disaster-recovery or security certification.
