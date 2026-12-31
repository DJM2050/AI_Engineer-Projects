# Forward-Deployed Engineering Delivery Playbook

## 1. Discover before building

Run a structured 60–90 minute discovery session with the business owner, process operator, system owner and security/privacy representative.

Capture:
- Business outcome and baseline: cycle time, backlog, error/rework rate and cost per case.
- Actors, workflow steps, exceptions, handoffs and approval authority.
- Systems of record, APIs, authentication, rate limits, webhooks and sandbox availability.
- Data classification, lawful purpose, retention, residency and access restrictions.
- Service objectives: availability, latency, recovery time and support ownership.

Deliverables: current-state workflow, stakeholder map, context diagram, integration inventory, data-flow diagram, risk register and measurable acceptance criteria.

## 2. Map the unfamiliar codebase

Before changing client code:
1. Identify entry points, service boundaries, build/test commands and deployment manifests.
2. Generate a module/import graph and identify critical dependencies.
3. Trace the target business flow from API/UI through services to persistence and external calls.
4. Locate tests, fixtures, migrations, feature flags, telemetry and secrets boundaries.
5. Record assumptions and unknowns in an architecture decision record.

Do not run untrusted scripts or migrations against client environments. Start read-only, use a disposable workspace and request authorization for any write.

## 3. Integrate through explicit contracts

Each adapter must define:
- Typed request/response schema and version.
- Authentication and least-privilege scope.
- Timeout, retry, backoff, rate limit and circuit-breaker behavior.
- Idempotency and duplicate-event handling.
- Correlation ID, structured logs and redaction policy.
- Error taxonomy, dead-letter/replay procedure and owner.

Use sandbox credentials and synthetic data first. Secrets must be injected at runtime and must never be committed.

## 4. Safe action lifecycle

```mermaid
sequenceDiagram
  participant Agent
  participant Policy
  participant Human
  participant Adapter
  participant ClientSystem
  Agent->>Policy: Propose typed action + evidence
  Policy->>Policy: Check identity, scope, risk, budget
  Policy->>Human: Request approval for material action
  Human-->>Policy: Approve / reject
  Policy->>Adapter: Signed, scoped authorization
  Adapter->>ClientSystem: Idempotent request
  ClientSystem-->>Adapter: Result / error
  Adapter-->>Agent: Outcome + correlation ID
```

Approval is not equivalent to execution. The execution adapter must independently verify the approval is authentic, current, scoped to the exact action and not replayed. High-risk or irreversible actions require stronger controls and may remain human-operated.

## 5. Test and release

- Unit and contract tests on every change.
- Integration tests against sandbox systems.
- Negative tests: expired credentials, malformed payloads, duplicate webhooks, rate limiting, timeout and partial outage.
- Security tests: prompt injection, tool overreach, cross-tenant access and secret leakage.
- UAT with named client owners and agreed acceptance criteria.
- Staged rollout, monitoring, rollback rehearsal and handover.

## 6. Client handover pack

Provide system context and sequence diagrams, API contracts, configuration guide, runbook, alert matrix, support escalation, data-retention map, known limitations, rollback steps and a 30-day improvement backlog.

## 7. Success measures

Report baseline and post-pilot values, sample size and measurement window. Recommended metrics:
- Median and p95 time from intake to validated record.
- Field-level extraction precision/recall and review rate.
- Workflow completion and exception rates.
- Human approval turnaround and rejection rate.
- Integration success, duplicate suppression and retry recovery.
- p50/p95 latency, token/model cost per successful case and availability.

Never report target values as achieved results.
