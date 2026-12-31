# Connector adapter contract — mock-first integration

## Purpose

ClientOps keeps vendor-specific SDKs outside the domain layer. CRM and ticketing integrations implement small typed ports; deterministic mocks are used in unit and CI tests.

## Ports

| Port | Operation | Required inputs | Expected result |
|---|---|---|---|
| CRMPort | `upsert_account` | account reference, fields, idempotency key | external account reference and create/update flag |
| SupportPort | `create_ticket` | account reference, summary, priority, idempotency key | external ticket reference and create flag |

## Adapter invariants

- Same idempotency key and same command returns the original receipt without creating a duplicate.
- Reusing a key for a different command fails closed.
- Adapter methods return a receipt; they do not decide whether the caller is authorized.
- Production adapters must enforce request timeouts, bounded retries, rate limits and vendor error mapping.
- Credentials are injected at runtime and scoped to the minimum required operations.
- Each operation carries tenant context and a correlation ID in the production integration layer.
- Webhook consumers verify signatures and timestamps before accepting events.

## Action authorization sequence

1. Agent proposes a typed action with source evidence.
2. Policy layer validates tenant, user scope, destination allowlist and risk class.
3. Human reviewer approves the exact action payload.
4. Execution service verifies approval binding, expiry and one-time use.
5. Adapter executes with an idempotency key.
6. Result and correlation metadata are appended to the audit trail.

The current mock adapters demonstrate idempotency only. They are not connected to the API approval endpoint and do not perform live CRM or ticketing operations.

## Test matrix

| Test | Expected behavior |
|---|---|
| First command | One synthetic record created |
| Identical replay | Original receipt returned; no duplicate |
| Same key, changed payload | Explicit conflict |
| Missing required field | Validation error |
| Remote timeout (production adapter) | Bounded retry, then recoverable failure/dead letter |
| Rate limit (production adapter) | Respect `Retry-After` and configured retry budget |
| Cross-tenant request (production adapter) | Denied before external call |
