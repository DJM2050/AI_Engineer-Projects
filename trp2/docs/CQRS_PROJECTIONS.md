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
4. It locks the tenant-scoped projection row and reads its last applied event sequence.
5. It reads only later events in database sequence order and applies the shared domain reducer.
6. The projection and its sequence checkpoint are upserted in the same transaction.
7. Read access is separately gated by `cases:read` and the same tenant RLS boundary.

Projection updates are incremental: after the first application, a repeat call with no new
events applies zero events. The PostgreSQL event repository acquires a transaction-scoped
per-case advisory lock before inserting, so repository writers allocate event sequences in
serialized commit order. The projection row lock serializes updates to an existing projection, and
the sequence guard prevents a stale snapshot from overwriting a projection that has already
advanced further. If a projection is missing, the projector replays the full case stream to
reconstruct it. The event log is never modified.

## Current implementation boundary

The reference projector uses a per-case sequence checkpoint and applies only new events.
If the projection is absent, it rebuilds from the complete event stream for that case. A
production consumer still needs partition-level scheduling, poison-event handling, replay
controls, projection-lag monitoring, schema-version compatibility, backfill throttling and
operational recovery procedures.

The current integration test applies the PostgreSQL migrations, uses a non-owner runtime
role, exercises tenant RLS, appends events, applies only the new event after a state change, verifies a no-op repeat, and
and verifies that another tenant cannot read the result. This does not constitute a
production load, disaster-recovery or security certification.
