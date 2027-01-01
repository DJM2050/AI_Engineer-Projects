# ClientOps AI — Reference Architecture (HLD)

**Version:** 0.3  
**Reference customer:** Northstar Services (fictional)  
**Deployment status:** Engineering reference; not a live customer deployment.

## 1. System context

ClientOps AI is a governed customer-operations decision-support platform. It consolidates customer, support and onboarding evidence, produces explainable account-health and case recommendations, and stages approved CRM/support actions. It does not autonomously mutate customer systems.

```mermaid
flowchart LR
    U[Customer Operations User] --> UI[Operations Workspace / API Client]
    UI --> API[FastAPI Protected API]
    IDP[OIDC Identity Provider] --> API
    API --> AUTH[JWT Verification + Tenant Membership]
    AUTH --> PG[(PostgreSQL)]
    API --> ORCH[Evidence-first Orchestrator]
    ORCH --> RET[ACL-filtered Retrieval]
    RET --> DOC[(Versioned Evidence Index)]
    ORCH --> MG[Budgeted Model Gateway]
    MG --> LLM[Approved Model Provider]
    ORCH --> POLICY[Default-deny Tool Policy]
    POLICY --> APPROVAL[Human Approval Ledger]
    APPROVAL --> OUTBOX[(Transactional Execution Outbox)]
    OUTBOX --> WORKER[Supervised Outbox Worker]
    WORKER --> ADAPTERS[Allowlisted CRM / Support Adapters]
    ADAPTERS --> CRM[CRM]
    ADAPTERS --> TICK[Support Platform]
    PG --> PROJ[CQRS Projection]
    PROJ --> UI
```

## 2. Trust boundaries

| Boundary | Controls | Non-goal / residual risk |
|---|---|---|
| User to API | OIDC JWT signature, issuer, audience, expiry, scopes; active tenant membership | Provider-specific configuration and operational rate limits remain deployment work |
| API to PostgreSQL | Tenant context set per transaction; RLS; append-only event and usage ledgers | Database owner/superuser bypass is an infrastructure trust boundary |
| Orchestrator to retrieval | Tenant and subject ACL filters; evidence references | Current retrieval baseline is lexical; semantic retrieval and document ACL synchronization remain future work |
| Orchestrator to model | Model route allowlist, classification, context and request-cost checks; monthly tenant budget reservation | Only mock provider exercised in CI; no real provider is configured |
| Orchestrator to tools | Default-deny tool registry, required scopes, risk classification and call/token budgets | Policy configuration must be reviewed as code |
| Approval to execution | Payload digest, tenant/requester binding, expiry, separation of duties, execution scope, atomic outbox handoff | External exactly-once effects require destination idempotency and reconciliation |
| Worker to external systems | Destination-specific adapter allowlist, durable lease, bounded retry, idempotency key and receipt | Vendor credentials, webhook verification and live adapters are not configured |

## 3. Governed write sequence

```mermaid
sequenceDiagram
    actor User
    participant API as Protected API
    participant Policy as Tool Policy
    participant DB as PostgreSQL Approval Ledger
    actor Approver
    participant Worker as Outbox Worker
    participant CRM as CRM Adapter

    User->>API: Propose action + idempotency key
    API->>Policy: Evaluate tool, scope and execution budget
    Policy-->>API: Allow proposal; require human approval
    API->>DB: Persist tenant/requester/payload digest/expiry
    DB-->>API: Approval ID
    API-->>User: Pending approval
    Approver->>API: Review exact command and approve
    API->>DB: Verify scope, tenant, separation of duties and digest
    DB-->>API: Approved
    User->>API: Consume approval
    API->>DB: Atomically mark consumed + insert outbox command
    DB-->>API: Outbox ID
    Worker->>DB: Lease eligible CRM command
    Worker->>CRM: Execute with stable idempotency key
    CRM-->>Worker: External receipt
    Worker->>DB: Persist receipt and delivery state
```

## 4. Data and event flow

1. API requests are authenticated and resolved to a verified subject plus active tenant membership.
2. Case changes append immutable events; projections are derived and can be rebuilt from the event stream.
3. Evidence is retrieved under tenant and subject ACL constraints. Recommendations retain source references and confidence metadata.
4. Model calls pass route/classification/context/cost checks and reserve monthly tenant budget before inference. Ambiguous provider outcomes remain pending for administrator reconciliation.
5. A proposed write is stored as a durable approval record. The approver reviews the canonical payload; the approval cannot be reused with a changed payload.
6. Approval consumption and outbox insertion commit in one database transaction. Workers lease commands and deliver through destination-specific adapters.
7. Delivery receipts, retries and dead-letter states support audit and reconciliation.

## 5. Deployment topology (target, not currently provisioned)

- **API tier:** stateless FastAPI replicas behind a TLS-terminating ingress; workload-specific readiness/liveness and rate limits.
- **Identity:** managed OIDC provider; secrets delivered through a deployment secret manager.
- **Data tier:** managed PostgreSQL with backups, point-in-time recovery, private networking and migration automation.
- **Worker tier:** independently scaled supervised workers, each enabled only for explicitly configured destinations.
- **Evidence tier:** encrypted object storage plus metadata/ACL registry; malware scanning and OCR/VLM workers.
- **Observability:** OpenTelemetry traces, structured audit logs, metrics for API latency, retrieval quality, model cost, approval ageing, outbox lag and dead-letter rate.
- **Model tier:** approved provider endpoints behind the budgeted gateway; no provider key is stored in source control.

## 6. Availability and failure behavior

| Failure | Required behavior |
|---|---|
| OIDC/JWKS unavailable | Fail closed; return authentication service unavailable, do not trust caller tenant |
| PostgreSQL unavailable | Fail closed for protected operations; no in-memory production fallback |
| Retrieval empty or evidence conflict | Abstain or route to human review; do not fabricate evidence |
| Model timeout / uncertain provider outcome | Keep reservation pending; reconcile provider-side usage before release/retry |
| Approval expired or payload changed | Reject; require a new proposal and approval |
| Worker crash before downstream call | Lease expires and work is retried |
| Worker crash after downstream acceptance | Reconcile using destination idempotency key before retrying |
| Destination unavailable | Bounded retries then dead-letter; alert and require controlled replay |

## 7. Architecture decision references

- [ADR-0003 — Multi-tenant persistence](ADR-0003-multitenant-persistence.md)
- [ADR-0004 — Governed action execution](ADR-0004-governed-action-execution.md)
- [OIDC authentication](OIDC_AUTHENTICATION.md)
- [Durable approval ledger](DURABLE_APPROVAL_LEDGER.md)
- [Outbox worker](OUTBOX_WORKER.md)
- [Model budget governance](MODEL_BUDGET_GOVERNANCE.md)

## 8. Open production gates

This HLD is not a deployment attestation. Production requires provider-specific identity configuration, external security review, live database backup/restore evidence, load and fault-injection tests, workload identity, vendor adapter certification, DLP and document security controls, monitoring/alerting, and client acceptance. Synthetic records and mock external adapters remain the default.
