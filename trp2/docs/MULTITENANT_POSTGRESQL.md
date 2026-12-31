# Multi-tenant PostgreSQL persistence — design and rollout

## Decision

Keep SQLite as the local deterministic adapter. Add PostgreSQL as the target persistence design for a multi-tenant pilot, using an append-only event log, rebuildable CQRS projection and transactional outbox. The SQL migration is a reference artifact; it has not been applied to a live database.

## Isolation model

1. Authenticate the user or service at the API gateway / identity provider.
2. Set the verified OIDC subject in transaction-local context and resolve an active `tenant_memberships` row. The membership registry is provisioned through a separate administrative workflow.
3. Establish tenant context inside each database transaction using transaction-local `set_config('app.tenant_id', tenant_uuid, true)`.
4. Set the selected tenant context and enforce PostgreSQL row-level security (RLS) on event, projection and outbox tables. Membership lookup has a separate subject-scoped RLS policy.
5. Use composite tenant-scoped keys and foreign keys so cross-tenant references cannot be formed accidentally.
6. Use a runtime DB role that does not own protected tables and has no `BYPASSRLS` privilege.

A caller-supplied `X-Tenant-Id` header is not an authentication mechanism. Do not expose a direct header-to-session-variable bridge to untrusted clients. The gateway must validate the principal and tenant membership first.

## Data model

- `case_events`: immutable source of truth; unique event and idempotency keys are tenant-scoped.
- `case_projection`: query-optimized current state; rebuildable from the event stream.
- `integration_outbox`: approved external commands committed atomically with workflow state. Workers lease and deliver commands with bounded retries and dead-letter handling.
- `tenants`: tenant registry.
- `tenant_memberships`: active subject-to-tenant membership and role mapping. Runtime lookup is subject-scoped; provisioning writes require a separate privileged administrative workflow.

## Transaction boundaries

For a write request, use one transaction:
- set tenant context locally;
- validate membership and case ownership;
- append the event with a tenant-scoped idempotency key;
- update the projection;
- insert an outbox command only when the event is an approved, policy-authorized action;
- commit.

For reads, set tenant context in the same transaction and query only tenant-scoped views. Never rely solely on application-side filtering.

## Migration sequence

1. Provision PostgreSQL and a dedicated migration role.
2. Apply `migrations/postgresql/001_tenant_event_store.sql`.
3. Create a non-owner runtime role with only required grants and no RLS bypass.
4. Implement OIDC/JWT verification, set verified subject context, and resolve active membership using the membership table. Keep provisioning permissions separate from runtime permissions.
5. Implement a PostgreSQL repository behind the event-store port.
6. Add integration tests with two tenants and explicit cross-tenant denial cases.
7. Rebuild projections from events and compare checksums/counts before cutover.
8. Run backup/restore and tenant export/deletion rehearsals before accepting real customer data.

## Required security tests before pilot

- Missing tenant context returns no rows and cannot insert.
- Missing subject context cannot resolve memberships; a subject cannot enumerate another subject's memberships.
- Suspended membership cannot establish an application tenant context.
- Tenant A cannot read, update or delete Tenant B records.
- Duplicate idempotency key in the same tenant returns the original result only for the same command.
- Same idempotency key in different tenants remains isolated.
- Runtime role cannot disable RLS or mutate historical events.
- Outbox workers cannot deliver a command for a tenant outside their leased job context.
- Connection pooling does not leak transaction-local tenant context.

## Known gap

The current FastAPI API and SQLite adapter are still single-tenant demo code. This migration and design do not by themselves implement authentication, tenant membership, PostgreSQL connectivity or production isolation. Those are explicit implementation gates, not completed capabilities.
