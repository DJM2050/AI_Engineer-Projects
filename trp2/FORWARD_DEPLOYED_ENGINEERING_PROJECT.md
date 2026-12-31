# Project B — ClientOps Forward Deployed Engineering Engagement

## Role objective

Embed with a fictional client team and make the ClientOps product work safely inside its existing environment. The engineer owns discovery, codebase comprehension, integration, deployment, acceptance, operations and handover—not merely the model or demo.

## Fictional client

**Northstar Services** is a mid-sized B2B services company using a CRM, shared mailbox, ticketing platform and PostgreSQL reporting database. Its onboarding team manually processes incoming customer requests. All names and data in the public demo are synthetic.

## Engagement stages

### B1. Discover and baseline
- Interview business owner, frontline operators, IT/application owner and security/privacy contact.
- Map the current workflow, exception paths, approval roles and systems of record.
- Agree measurable business outcomes: processing time, rework, completeness, SLA attainment and unit cost.
- Produce stakeholder map, current-state swimlane, context diagram, data-flow map and risk register.

### B2. Understand the client's codebase
- Inventory repositories, services, build commands, test suites and deployment topology.
- Build module/import graph and trace the onboarding path end to end.
- Identify data models, API contracts, migrations, secrets, feature flags and telemetry.
- Document assumptions and unknowns before proposing changes.
- Use read-only access first; isolate untrusted code and fixtures.

### B3. Integrate
- Implement typed CRM and ticketing adapters behind ports/interfaces.
- Support OAuth/API-key authentication through secret injection; no credentials in source.
- Add webhook signature verification, idempotency, replay protection and schema versioning.
- Apply rate limits, timeouts, bounded retries, circuit breakers and dead-letter handling.
- Add correlation IDs, structured audit logs and PII redaction.
- Keep write operations disabled until the client's owner approves the exact scopes and test plan.

### B4. Deploy and validate
- Build reproducible Docker images and environment-specific configuration.
- Deploy to a sandbox/staging environment with synthetic data.
- Run adapter contract tests and end-to-end acceptance scenarios.
- Exercise timeout, duplicate webhook, expired credential, partial outage and rollback scenarios.
- Conduct security and privacy review before production access.

### B5. Operate and hand over
- Stage rollout behind a feature flag and agreed change window.
- Monitor integration success, queue age, exceptions, latency and cost.
- Rehearse rollback and incident escalation.
- Deliver runbooks, architecture records, API docs, support ownership and a prioritized backlog.

## Client acceptance criteria

1. Existing client workflow remains available during pilot and rollback.
2. Duplicate webhook delivery does not create duplicate tickets or CRM records.
3. Every proposed external write has an audit trail and independently verified approval.
4. Data access is tenant-scoped and least-privilege.
5. Failure modes are observable and recoverable.
6. Business KPIs are measured against an agreed baseline and sample window.
7. Client operators can explain the review queue and escalation path.

## FDE evidence pack

- Discovery brief and stakeholder map.
- Current/future-state workflow and architecture diagrams.
- Codebase map, interface inventory and ADRs.
- OpenAPI/JSON schemas and adapter contract tests.
- Sandbox deployment guide and configuration matrix.
- Security/privacy checklist and threat model.
- UAT results, baseline/delta report and known limitations.
- Runbook, rollback procedure and client handover.

## Explicit boundary

This repository contains a synthetic reference implementation and delivery method. It is not connected to Northstar Services or any real CRM, mailbox or ticketing tenant. Live deployment requires client authorization, approved credentials, security review and environment-specific validation.
