# Integration readiness checklist

Use this checklist before connecting ClientOps AI to any client system. Mark an item complete only when evidence is attached to the delivery record.

## Identity and access
- [ ] Client-approved service identity exists for the target environment.
- [ ] OIDC/OAuth issuer, audience, token lifetime and key rotation are documented.
- [ ] Required scopes and role mappings are least-privilege.
- [ ] Tenant identity is derived from verified membership, not caller-supplied headers.
- [ ] Secrets are held in an approved secret manager and are not committed or logged.
- [ ] Human approver identity and separation-of-duties rules are defined.

## API and integration
- [ ] OpenAPI or equivalent interface specification is versioned.
- [ ] Sandbox endpoint and synthetic test tenant are available.
- [ ] Rate limits, pagination, timeout and payload limits are known.
- [ ] Idempotency behavior is documented and contract-tested.
- [ ] Retryable and non-retryable errors are classified.
- [ ] Webhook signature validation and replay protection are defined where applicable.
- [ ] Read/write operations are separated and individually allowlisted.
- [ ] Connector has a kill switch and a tested disable path.

## Data governance
- [ ] Data classification and allowed processing purposes are approved.
- [ ] Retention, deletion, residency and backup requirements are recorded.
- [ ] Prompt and log redaction rules are tested.
- [ ] Model-provider data retention and training terms are approved.
- [ ] Low-confidence and sensitive cases route to human review.
- [ ] Source evidence is retained for each recommendation.

## Reliability and operations
- [ ] Correlation IDs flow across API, model, policy and connector boundaries.
- [ ] Metrics cover latency, errors, retries, cost and approval outcomes.
- [ ] Dead-letter and reconciliation ownership is assigned.
- [ ] Outage and downstream timeout scenarios are tested.
- [ ] Rollback and kill-switch procedures are rehearsed.
- [ ] Runbook, on-call routing and client escalation are approved.

## Acceptance evidence
- [ ] Contract tests pass against the sandbox.
- [ ] Tenant-isolation tests pass against the target database and runtime role.
- [ ] Approval tampering, replay and expiry tests pass.
- [ ] Load and rate-limit tests meet agreed pilot thresholds.
- [ ] Security review has no unresolved critical/high findings.
- [ ] Client workflow owner signs functional acceptance.
- [ ] Client platform/security owner signs operational acceptance.

**Release rule:** any unchecked identity, tenant-isolation, approval, data-governance or rollback item blocks production write access.
