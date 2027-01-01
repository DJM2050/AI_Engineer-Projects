# TRP2 implementation status

**Repository:** `DJM2050/AI_Engineer-Projects`  
**Project path:** `trp2/`  
**Reference client:** Northstar Services (fictional)  
**Product:** ClientOps AI

## Verified implementation

| Capability | Current evidence | Status |
|---|---|---|
| FastAPI case API and event lifecycle | Automated API and domain tests | Implemented local reference |
| SQLite event store | Append-only/idempotency tests | Implemented local reference |
| PostgreSQL tenant schema | Migrations 001–004 applied in PostgreSQL 16 CI | CI integration-tested |
| OIDC JWT verifier | Asymmetric algorithm allowlist, JWKS, issuer/audience/expiry, multi-audience authorized-party validation and scope extraction | Unit-tested with generated RSA keys |
| Tenant membership resolver | Subject-scoped RLS lookup, active membership and cross-tenant denial | PostgreSQL 16 CI integration-tested |
| FastAPI authentication dependency | Bearer extraction, tenant header validation and 400/401/403/503 mapping | Unit-tested with TestClient |
| Protected PostgreSQL API factory | OIDC-authenticated case creation/read, policy-gated action proposals, separated approval and outbox handoff | PostgreSQL 16 CI end-to-end integration-tested |
| Tenant-scoped approval ledger | Payload digest, expiry and separation-of-duties tests | CI integration-tested |
| Atomic approval-to-outbox handoff | Same-transaction consume and outbox insert | CI integration-tested |
| Outbox leasing | `FOR UPDATE SKIP LOCKED`, ownership and concurrent lease tests | CI integration-tested |
| Retry/dead-letter | Retry limit and expired final-attempt recovery | CI integration-tested |
| Destination-aware outbox dispatch | Allowlisted CRM/support adapters, payload digest validation, receipt persistence and connector-specific leasing | PostgreSQL 16 CI integration-tested |
| Outbox worker service | Per-batch workload principal refresh, bounded dispatch, idle polling and graceful shutdown | Unit-tested; production workload identity and live connector operations pending |
| CQRS case projection | Incremental per-case sequence checkpoint, shared domain reducer, tenant-scoped upsert and stale-snapshot guard | PostgreSQL 16 CI integration-tested |
| Monthly model budget ledger | Admin-provisioned tenant limits, serialized reservations, settlement, release and append-only usage | PostgreSQL 16 CI integration-tested |
| Budgeted model gateway | Pre-inference reservation, actual-usage settlement, pending-trace replay guard and ambiguous-outcome hold | PostgreSQL 16 CI integration-tested with mock provider |
| Agent tool policy | Default deny, scopes, risk class and budgets | Unit-tested |
| Evidence-first orchestration | Tenant validation, evidence grounding and confidence gates | Unit-tested |
| LangGraph adapter | Optional StateGraph over retrieval/recommendation ports; writes remain approval-gated | CI-tested |
| Model gateway | Model route allowlist, tenant/scope, classification, context and cost controls | Unit-tested; mock provider only |
| Model recommender | JSON-constrained typed recommendation with evidence references, baseline redaction and cost-overrun fail-closed behavior | Unit-tested; mock provider only |
| Prompt redaction | Common email, bearer, AWS/GitHub token and private-key patterns | Unit-tested; not full DLP |
| Document chunking | Versioned overlapping chunks with source offsets and preserved ACL metadata | Unit-tested |
| Lexical retrieval | BM25 with tenant and subject ACL filtering; Unicode tokenization | Unit-tested |
| Retrieval evaluation | Precision@k, recall@k and MRR for frozen query sets | Unit-tested |
| Synthetic end-to-end demo | Evidence → recommendation → approval → MockCRM | CI smoke-tested |
| FDE delivery pack | Discovery, system inventory, architecture and release checklists | Documented |

The verified CI run at commit `badfa765` reported **147 tests passed**, Ruff checks passed, and both synthetic workflow and retrieval evaluation smoke tests completed successfully. PostgreSQL 16 CI exercised tenant isolation, subject-scoped membership resolution, OIDC-authenticated API case creation/read, policy-gated action proposals, deterministic proposal idempotency, approver-only payload visibility, separation of duties, pending/approved expiry transitions, atomic approval-to-outbox handoff and cross-tenant denial, concurrent and destination-aware leasing, lease ownership, CRM/support mock dispatch, connector receipt persistence, dead-letter handling, incremental CQRS projection checkpoints and per-case serialized event appends, model budget reservation/settlement and append-only usage protection. OIDC JWT tests covered generated RSA keys, issuer/audience/expiry, signatures and authorized-party validation; worker service tests covered principal refresh and graceful shutdown.

## Explicitly not production-ready

The repository is not a live client deployment. The following are still required:

1. **Identity/API:** configure provider-specific issuer/audience/JWKS values, deployment secrets, rate limits and production readiness/health checks for the protected PostgreSQL API.
2. **API integration:** add audit event streaming, approval notifications and operational controls around the tested durable action/approval/outbox routes.
3. **Worker operations:** deploy the supervised worker with workload identity, implement vendor-specific adapters, metrics/alerts, dead-letter replay and downstream idempotency reconciliation.
4. **AI orchestration:** connect an approved real provider, route every inference through the budgeted gateway, and add durable LangGraph checkpointing. Current provider tests use a mock; there is no real LLM inference.
5. **RAG:** extend BM25 baseline to durable chunking, semantic embeddings, hybrid retrieval, reranking, source freshness and measured citation quality.
6. **Document intelligence:** add secure object storage, malware scanning, OCR/VLM escalation and document-level ACL synchronization.
7. **Production assurance:** run threat modeling, external security review, load testing, restore/rollback rehearsal, fault injection and client acceptance.

## Current engineering rule

No live customer data, production credentials, external write access or production-readiness claim is authorized by this repository state. Keep synthetic data and mock connectors until the relevant client owners approve the integration and security gates.
