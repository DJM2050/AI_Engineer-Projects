# ClientOps AI architecture — HLD and LLD

## 1. Architecture status

This is the target reference architecture for the Northstar Services B2B pilot. The current
repository contains a working local FastAPI/SQLite reference, typed mock connectors, policy
evaluation, an in-memory approval runtime and PostgreSQL schema artifacts. OIDC/JWT integration,
production RLS verification, durable approval repository, outbox worker, model gateway and
client-system connectivity are not yet implemented. The diagrams below distinguish target
components from currently implemented components.

## 2. High-level design (HLD)

```mermaid
flowchart TB
  subgraph Client["Client channels and systems"]
    U[Customer Success / Support]
    CRM[CRM]
    TKT[Ticketing]
    DOC[Email / Forms / Documents]
  end

  subgraph Edge["Edge and identity boundary"]
    GW[API Gateway / WAF]
    IDP[OIDC Identity Provider]
  end

  subgraph App["ClientOps application trust zone"]
    API[FastAPI Application]
    ING[Ingestion and Schema Validation]
    EXT[Document Extraction]
    RET[Evidence Retrieval]
    ORCH[Bounded Workflow Orchestrator]
    POL[Tool Policy / Budget Gate]
    APR[Human Approval]
    ADP[Typed Connector Adapters]
  end

  subgraph Data["Tenant data boundary"]
    PG[(PostgreSQL Event Store)]
    PROJ[(CQRS Projection)]
    OUT[(Transactional Outbox)]
    OBJ[(Encrypted Object Storage)]
    VEC[(Tenant-scoped Vector Index)]
  end

  subgraph AI["AI provider boundary"]
    MG[Model Gateway]
    LLM[Approved LLM / Embedding Provider]
  end

  U --> GW
  DOC --> GW
  GW --> API
  IDP --> GW
  API --> ING --> EXT
  EXT --> OBJ
  API --> RET
  RET --> VEC
  RET --> PG
  ORCH --> RET
  ORCH --> MG --> LLM
  ORCH --> POL --> APR
  APR --> OUT
  OUT --> ADP
  ADP --> CRM
  ADP --> TKT
  API --> PG
  PG --> PROJ
```

### Trust boundaries

1. **Client boundary:** untrusted documents and user requests. Validate size, type, schema and
   content before processing.
2. **Identity boundary:** gateway validates token signature, issuer, audience, expiry and tenant
   membership. Tenant IDs are never accepted solely from request headers.
3. **Application boundary:** orchestrator can request tools only through a default-deny policy.
   Model output is untrusted data, never an authorization decision.
4. **Data boundary:** tenant-scoped database and object/vector storage. Apply RLS and tenant
   filters at storage boundaries, not only in application code.
5. **Provider boundary:** send only approved, minimized data to model providers. Enforce provider
   allowlists, retention policy and regional constraints.
6. **Connector boundary:** outbound writes use typed adapters, idempotency keys, approval records,
   rate limits and audit correlation IDs.

## 3. Logical component responsibilities

| Component | Responsibility | Required control |
|---|---|---|
| API / ingress | Request validation and routing | Authentication, quotas, schema validation |
| Extraction | Parse and normalize source documents | File limits, malware scanning, confidence threshold |
| Retrieval | Fetch relevant tenant-owned evidence | Tenant filter, ACL filter, citations |
| Orchestrator | Coordinate bounded workflow stages | Deadline, retry and token budgets |
| Model gateway | Route approved model calls | Provider allowlist, redaction, cost ceiling |
| Tool policy | Decide whether a tool may be called | Default deny, scope, risk and budget checks |
| Approval service | Capture human decision | Payload binding, expiry, separation of duties |
| Event store | Immutable business event history | Tenant RLS, idempotency, append-only |
| Projection | Fast case/account reads | Rebuildable, tenant-scoped |
| Outbox worker | Deliver approved connector commands | Lease, retry, deduplication, dead-letter |
| Connector | Translate internal command to vendor API | Typed contract, timeout, idempotency |

## 4. Action approval sequence (LLD)

```mermaid
sequenceDiagram
  participant User
  participant API
  participant Agent as Workflow Orchestrator
  participant Policy as Tool Policy
  participant Approval as Approval Service
  participant DB as Tenant Database
  participant Worker as Outbox Worker
  participant CRM as CRM / Ticketing

  User->>API: Submit request
  API->>Agent: Validated tenant-scoped case
  Agent->>Policy: Evaluate tool, scope and budget
  Policy-->>Agent: Allow proposal; approval required
  Agent->>Approval: Propose exact structured payload
  Approval->>DB: Persist pending approval + payload digest
  Approval-->>User: Approval request and evidence
  User->>API: Approve exact action
  API->>Approval: Approver identity + approval ID
  Approval->>DB: Conditional pending → approved
  DB-->>Approval: Approved record
  Approval-->>API: Approval receipt
  API->>Approval: Consume approved action
  Approval->>DB: Atomic consume + outbox insert
  DB-->>Approval: Outbox item
  Worker->>DB: Lease pending command
  Worker->>CRM: Execute with idempotency key
  CRM-->>Worker: External receipt
  Worker->>DB: Mark delivered / reconcile
```

The current in-memory runtime implements the policy, proposal, payload digest, expiry,
separation-of-duties and one-time consumption portions for local tests. The durable SQL
migration defines a database approval ledger. The production transaction and worker sequence
remains a target until a repository adapter and PostgreSQL integration tests are complete.

## 5. Deployment topology (target)

```mermaid
flowchart LR
  subgraph Public["Public ingress"]
    WAF[WAF / API Gateway]
  end
  subgraph Private["Private application network"]
    APP[API + Orchestrator]
    WORKER[Connector Worker]
    MODEL[Model Gateway]
  end
  subgraph Persistence["Private data network"]
    DB[(PostgreSQL HA)]
    CACHE[(Cache)]
    OBJ[(Object Storage)]
    VEC[(Vector Store)]
  end
  subgraph External["Approved external services"]
    IDP[Identity Provider]
    CRM[CRM]
    HELP[Ticketing]
    LLM[Model Provider]
  end
  WAF --> APP
  IDP --> WAF
  APP --> DB
  APP --> CACHE
  APP --> OBJ
  APP --> VEC
  APP --> MODEL --> LLM
  DB --> WORKER
  WORKER --> CRM
  WORKER --> HELP
```

### Deployment constraints

- Keep PostgreSQL, object storage and vector storage on private network paths.
- Use managed identity or short-lived workload credentials where supported.
- Store secrets in a dedicated secret manager; rotate and audit access.
- Separate API and worker identities. Workers receive only the permissions required to lease
  and deliver approved commands.
- Use separate development, staging and production environments and tenant datasets.
- Enforce outbound egress allowlists for model and connector destinations.
- Encrypt data in transit and at rest; define key ownership and rotation.
- Centralize structured logs, metrics and traces without logging raw sensitive document content.

## 6. API and event contracts

| Interface | Method / event | Purpose | Security |
|---|---|---|---|
| `/cases` | POST | Create a case | Authenticated tenant + idempotency key |
| `/cases/{case_id}/events` | GET | Read event history | Tenant-scoped read permission |
| `/actions/{approval_id}/approve` | POST (target) | Approve proposed action | `actions:approve`, same tenant, payload-bound |
| `/actions/{approval_id}/execute` | Internal worker command | Deliver approved action | `actions:execute`, tool scope, one-time consume |
| `case.created` | Domain event | Record intake | Append-only |
| `action.proposed` | Domain event | Record requested write | Append-only |
| `action.approved` | Domain event | Record human decision | Append-only |
| `action.delivered` | Integration event | Record connector receipt | Append-only |

The existing API is a local demonstration and does not yet expose the target approval routes or
OIDC authorization. Keep the interface table as a target contract until implementation and tests
are merged.

## 7. Reliability and failure behavior

| Failure | Expected behavior |
|---|---|
| Model timeout | Bounded retry; then abstain or route to human review |
| Retrieval returns no evidence | No unsupported recommendation; ask for missing context |
| Low extraction confidence | Hold for review; do not create trusted account data |
| Policy denies tool | Stop; record denial reason without exposing sensitive internals |
| Approval expires | Do not execute; require a new proposal |
| Duplicate command | Reuse downstream idempotency key; never create a second side effect |
| Connector timeout after send | Reconcile using external idempotency key before retry |
| Outbox attempts exhausted | Dead-letter, alert owner, retain replay evidence |
| Tenant context missing | Fail closed; return no data and allow no writes |

## 8. Non-functional targets to agree with the pilot client

These are proposed targets, not measured performance claims:

- API p95 latency: define separately for ingestion and read endpoints.
- Model response budget: workflow-specific deadline and maximum token/cost envelope.
- Availability: agree pilot support hours and recovery objective before production.
- Audit completeness: every external action correlated to request, approval and connector receipt.
- Recovery: define RPO/RTO and rehearse database restore and outbox reconciliation.
- Accessibility and localization: validate supported languages and customer-facing text with users.

## 9. Architecture decision gates

Do not select a vector database, model provider, cloud region, managed workflow engine or
production deployment target until data residency, security, cost, client environment and
operational ownership are confirmed. Keep vendor-specific integrations behind ports.
