# ADR-0003: Multi-tenant persistence and event delivery

- **Status:** Accepted as target architecture; implementation pending.
- **Date:** 2027-01-01
- **Context:** ClientOps is a B2B SaaS product. A shared database can reduce operational overhead but creates a high-impact cross-tenant data exposure risk.
- **Decision:** Use PostgreSQL with forced row-level security, tenant-scoped composite keys, an append-only event log, rebuildable CQRS projections and a transactional outbox. Keep SQLite for isolated local tests.
- **Alternatives considered:** One database per tenant (stronger blast-radius isolation but higher operational overhead); application-only tenant filters (rejected because a missed filter can expose another tenant's data).
- **Consequences:** Every transaction must set verified tenant context. Runtime roles must not own tables or bypass RLS. Integration workers must preserve tenant scope. Schema migrations and cross-tenant security tests become release gates.
- **Revisit when:** regulatory residency requirements, very large tenants, noisy-neighbor effects or contractual isolation obligations justify database-per-tenant deployment.
