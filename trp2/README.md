# TRP2 Capstone — ClientOps Intelligence Platform

**Two role tracks. One end-to-end client problem.** This capstone is designed against the 10 Academy TRP2 competency map: AI engineering, agentic engineering, data engineering, ML evaluation, production integration and forward-deployed delivery.

> Status: implementation starter and engineering specification. The code in this folder is a local reference implementation; it is not a live client deployment and does not claim measured production performance.

## The client problem

A fictional mid-market B2B SaaS company receives customer onboarding documents, support requests and operational updates through email, forms and spreadsheets. Customer-success and support teams manually extract information, look up account records, assess onboarding and renewal risk, and update a CRM or ticketing platform. This causes slow turnaround, inconsistent data, weak audit trails and avoidable rework.

**Product:** ClientOps AI — a B2B SaaS customer-operations intelligence platform. It ingests documents and events, extracts structured records, assesses account health using explainable signals, retrieves supporting knowledge, proposes next actions and integrates with client systems under explicit policy and approval controls. The reference client, Northstar Services, is fictional.

## Track A — AI Engineer

Build and improve the intelligence product itself:

1. **Document intelligence:** text-first extraction, schema validation, confidence scoring and escalation to a vision-language model when text extraction is insufficient.
2. **Knowledge and data agents:** grounded retrieval over versioned documents and read-only SQL tools with query allowlists.
3. **Agentic workflow:** LangGraph-style state machine with planner, extractor, verifier and reviewer roles; bounded tools, deadlines, retry budgets and approval checkpoints.
4. **ML engineering:** baseline extraction, curated evaluation set, error taxonomy, model routing and optional LoRA fine-tuning only after a measured failure is identified.
5. **Evaluation:** task accuracy, field-level precision/recall, groundedness, abstention, latency and cost per successful task.

## Track B — Forward Deployed Engineer

Deploy the same product into an unfamiliar client environment:

1. Discover the client's workflow, systems, owners, data contracts, security boundaries and success metrics.
2. Map the existing codebase and integration surface before changing it; produce a system context map, dependency map and interface inventory.
3. Implement adapters for CRM, ticketing, scheduling and messaging systems behind typed contracts.
4. Run a sandbox pilot using synthetic or client-authorized test data; add idempotency, retries, rate limits, tracing and dead-letter handling.
5. Operate a controlled rollout with client acceptance tests, runbooks, monitoring, rollback and handover.

## Reference architecture

```mermaid
flowchart LR
  A[Email / Forms / Files] --> B[Ingestion API]
  B --> C[Document Parser]
  C --> D[Schema + Confidence Gate]
  D -->|High confidence| E[Validated Record]
  D -->|Low confidence| F[Human Review / VLM Escalation]
  E --> G[Event Store + PostgreSQL]
  F --> G
  G --> H[Agent Orchestrator]
  H --> I[Knowledge Retrieval]
  H --> J[Read-only Data Tools]
  H --> K[Model Gateway]
  H --> L[Action Proposal]
  L --> M[Policy + Approval Gate]
  M --> N[CRM / Ticketing / Calendar]
  B -.-> O[Tracing + Audit]
  H -.-> O
  M -.-> O
```

## Implementation in this folder

- `src/clientops/domain.py` — typed events and workflow invariants.
- `src/clientops/store.py` — append-only SQLite event store with idempotency.
- `src/clientops/postgres_store.py` — optional psycopg 3 tenant-scoped event repository; requires verified tenant and actor context.
- `src/clientops/postgres_projection.py` — tenant-scoped rebuildable CQRS case projection reconstructed atomically from the append-only event stream.
- `src/clientops/postgres_approvals.py` — durable approval persistence and atomic approval-consume/outbox handoff with tenant-scoped RLS.
- `src/clientops/postgres_outbox.py` — tenant-scoped outbox leasing, lease ownership, retry and dead-letter state adapter.
- `src/clientops/outbox_dispatcher.py` — allowlisted CRM/support command dispatch, digest validation, bounded retries and idempotent replay after uncertain delivery.
- `src/clientops/postgres_model_budget.py` — tenant-scoped monthly model cost reservation, settlement, release and stale-reservation expiry.
- `src/clientops/identity.py` — trusted principal contract and scope checks.
- `src/clientops/oidc.py` — asymmetric JWT verification, JWKS key resolution and subject-scoped PostgreSQL tenant membership checks.
- `src/clientops/auth_dependencies.py` — FastAPI Bearer-token dependency with tenant context validation and 400/401/403/503 error mapping.
- `src/clientops/postgres_api.py` — protected PostgreSQL API factory for tenant-scoped cases, policy-gated action proposals, separated approvals and outbox handoff; external dispatch remains worker-managed.
- `src/clientops/connectors.py` — typed CRM/support connector ports and deterministic idempotent mock adapters.
- `src/clientops/policy.py` — default-deny agent tool allowlist, scope checks, approval classification and call/token budgets; tool-specific scope is rechecked at execution.
- `src/clientops/agent_runtime.py` — tenant- and payload-bound action proposals, expiring approvals, separation of duties and one-time execution guard (in-memory reference only).
- `src/clientops/orchestration.py` — evidence-first workflow coordinator with tenant validation, grounding checks and approval-gated action proposals; no LLM calls or external writes.
- `src/clientops/langgraph_adapter.py` — optional LangGraph `StateGraph` adapter over the same evidence and policy boundaries; deterministic ports, no model inference.
- `src/clientops/model_gateway.py` — provider-neutral model allowlist, tenant/scope checks, data classification, context and cost budgets.
- `src/clientops/budgeted_model_gateway.py` — monthly budget reservation before inference, actual-usage settlement and ambiguous-outcome protection.
- `src/clientops/model_recommender.py` — JSON-constrained model-backed recommender that returns typed output for downstream evidence and policy validation.
- `src/clientops/redaction.py` — baseline email/secret redaction used before model prompts; not a full DLP system.
- `src/clientops/chunking.py` — versioned overlapping document chunks with preserved source offsets and ACL metadata.
- `src/clientops/retrieval.py` — tenant- and subject-ACL-scoped BM25 lexical retrieval with versioned evidence and separate relevance/confidence fields.
- `src/clientops/retrieval_eval.py` — offline precision@k, recall@k and MRR evaluation for frozen retrieval cases.
- `src/clientops/extraction.py` — deterministic text extraction baseline and confidence-based escalation.
- `src/clientops/api.py` — FastAPI endpoints for case creation, event history and approval.
- `tests/` — deterministic tests for workflow, extraction, retrieval, API lifecycle, principal validation, mock connector idempotency, action policy, budgeted model invocation, worker lifecycle and PostgreSQL integration.
- `src/clientops/account_health.py` — explainable B2B account-health scoring baseline (not a churn probability model).
- `docs/B2B_PRODUCT_BRIEF.md` — personas, workflows, pilot boundaries and KPI definitions.
- `docs/B2B_DATA_CONTRACTS.md` — canonical account/signal contracts and schema governance.
- `docs/DEMO_SCENARIOS.md` — onboarding, support triage, account health, outage and schema-drift scenarios.
- `docs/DELIVERY_PLAYBOOK.md` — forward-deployed discovery, integration and release playbook.
- `docs/ARCHITECTURE_HLD_LLD.md` — high-level architecture, logical components, trust boundaries, approval sequence and target deployment topology.
- `docs/CLIENT_DISCOVERY_PACK.md` — stakeholder map, workflow discovery, system inventory, baseline metrics and pilot gates.
- `docs/INTEGRATION_READINESS_CHECKLIST.md` — identity, API, data-governance, reliability and production release checks.
- `docs/CONNECTOR_CONTRACTS.md` — mock-first CRM/support adapter contracts, idempotency and action authorization sequence.
- `docs/AGENT_TOOL_GOVERNANCE.md` — agent tool allowlisting, approval binding, runtime controls and security evaluation gates.
- `docs/THREAT_MODEL.md` — STRIDE and AI-specific abuse cases, trust boundaries, implemented controls and production release gates.
- `docs/OIDC_AUTHENTICATION.md` — JWT verification, JWKS configuration, tenant membership resolution and API integration boundary.
- `docs/WORKER_OPERATIONS.md` — worker identity, polling lifecycle, retry/dead-letter operations and deployment gates.
- `docs/ACTION_RUNTIME.md` — proposal/approval/execution lifecycle, security invariants and production limitations.
- `docs/ORCHESTRATION.md` — deterministic workflow stages, evidence validation and extension contract for a future LangGraph/model adapter.
- `docs/LANGGRAPH_ADAPTER.md` — optional graph setup, security boundaries and current limitations.
- `docs/MODEL_GATEWAY.md` — provider contract, model route policy, data classification and cost controls.
- `docs/MODEL_COST_GOVERNANCE.md` — monthly reservation/settlement lifecycle and operational integration boundary.
- `docs/MODEL_BUDGET_GOVERNANCE.md` — budget-enforced provider invocation, trace replay protection, in-flight reservation protection and uncertain billing reconciliation.
- `examples/run_agent_demo.py` — runnable synthetic evidence → approval → mock CRM workflow.
- `examples/evaluate_retrieval.py` and `data/retrieval_eval_cases.json` — frozen synthetic BM25 evaluation smoke test.
- `docs/RUN_AGENT_DEMO.md` — setup, execution and expected demo boundaries.
- `migrations/postgresql/002_action_approvals.sql` — durable approval ledger and execution outbox with RLS and guarded state transitions.
- `migrations/postgresql/003_model_cost_governance.sql` — tenant monthly model budgets, reservations and append-only usage events.
- `migrations/postgresql/004_outbox_external_receipt.sql` — JSONB connector receipt persisted with outbox delivery.\n- `migrations/postgresql/005_model_budget_inflight.sql` — explicit pre-inference versus in-flight reservation states to prevent unsafe expiry of uncertain provider outcomes.
- `docs/DURABLE_APPROVAL_LEDGER.md` — durable approval model and atomic outbox handoff.
- `docs/POSTGRES_APPROVAL_ADAPTER.md` — PostgreSQL adapter contract, runtime requirements and validation status.
- `tests/test_postgres_integration.py` — PostgreSQL 16 approval/outbox lifecycle, tenant isolation and approved-command-to-mock-CRM/support dispatch and CQRS projection integration tests (enabled in CI).
- `tests/test_outbox_dispatcher.py` — dispatcher allowlist, payload integrity, destination-aware leasing, retry and uncertain-delivery tests.
- `tests/test_postgres_projection.py` — projector scope and input validation tests.
- `tests/test_oidc.py` — generated-key JWT signature, issuer, audience, expiry, scope and tenant membership tests.
- `tests/test_auth_dependencies.py` — FastAPI bearer-token extraction, tenant header and auth error mapping tests.
- `tests/test_postgres_api.py` — protected case API scope checks, tenant namespace isolation and idempotent request handling.
- `tests/test_worker_service.py` — worker scope validation, batch execution and graceful shutdown behavior.
- `docs/OUTBOX_WORKER.md` — outbox leasing, at-least-once delivery semantics, retry and reconciliation controls.
- `docs/CQRS_PROJECTIONS.md` — event replay, tenant-scoped read-model rebuilds and production projection-consumer requirements.
- `docs/EVALUATION_PLAN.md` — benchmark protocol and reporting template.
- `docs/IMPLEMENTATION_STATUS.md` — verified capabilities, CI evidence and explicit production gaps.\n- `docs/REFERENCE_ARCHITECTURE.md` — HLD context diagram, trust boundaries, governed-write sequence, target deployment topology and failure behavior.
- `docs/MULTITENANT_POSTGRESQL.md` — PostgreSQL, row-level security, CQRS and rollout gates.
- `migrations/postgresql/001_tenant_event_store.sql` — reference tenant-scoped schema, RLS policies, append-only trigger and transactional outbox.
- `docs/ADR-0003-multitenant-persistence.md` — persistence architecture decision and trade-offs.
- `docs/ADR-0004-governed-action-execution.md` — policy, approval, durable outbox and delivery-semantics decision.

## Quick start

Optional dependencies:
- `.[postgres]` installs the psycopg 3 adapter for PostgreSQL approval and outbox persistence.
- `.[agent]` installs LangGraph for the optional graph adapter.
- `.[auth]` installs PyJWT with cryptographic key support for OIDC token verification.
- CI installs `.[dev,postgres,agent,auth]` and runs PostgreSQL-backed integration tests.


```bash
cd trp2
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
python -m pip install -e ".[dev,postgres,auth]"  # add [agent] for LangGraph
pytest -q
python examples/run_agent_demo.py
python examples/evaluate_retrieval.py
uvicorn clientops.api:app --reload
```

The API stores local demo events in `./clientops.db`. Set `CLIENTOPS_DB_PATH` to change the path. Do not use the demo database for production or regulated personal data.

## API walkthrough

```bash
curl -X POST http://127.0.0.1:8000/cases \\
  -H 'content-type: application/json' \\
  -H 'idempotency-key: demo-case-001' \\
  -d '{"customer_ref":"SYNTH-1001","request_type":"onboarding","summary":"Synthetic onboarding request"}'

curl http://127.0.0.1:8000/cases/SYNTH-1001/events
```

## Acceptance criteria

- Repeating a command with the same idempotency key does not append a duplicate event.
- Events are append-only; current state is derived by replay.
- Invalid state transitions fail closed.
- Low-confidence extraction is marked for review, not silently accepted.
- External actions are represented as proposals until approval is recorded.
- Every integration has a typed contract, timeout, retry policy and audit correlation ID.
- No benchmark score or production-readiness claim is published without reproducible evidence.

## Evidence to publish as the project matures

1. Architecture decision records and client discovery pack.
2. Synthetic benchmark dataset, frozen test split and baseline results.
3. Evaluation report with confidence intervals and error analysis.
4. OpenAPI specification and adapter contract tests.
5. Docker image, CI run, SBOM and vulnerability scan.
6. Deployment runbook, rollback rehearsal and client acceptance report.

## Alignment to TRP2

| TRP2 competency | Evidence in this capstone |
|---|---|
| Agentic engineering | bounded workflow roles, tool policies and approval |
| AI-native software development | spec-first implementation, typed contracts and tests |
| Data engineering | append-only events, idempotency and replay |
| ML engineering | extraction baseline, confidence routing and evaluation plan |
| Evaluation and reliability | frozen test set, metrics, error analysis and regression gates |
| Production integration | FastAPI, adapters, tracing and safe external actions |
| Forward-deployed delivery | discovery, codebase mapping, client acceptance and runbooks |

## Next increments

- Add durable LangGraph checkpointing and explicit human-interrupt resume semantics; keep the current graph adapter and PostgreSQL approval/outbox boundary as the execution authority.
- Add durable document/object storage, malware scanning, OCR/VLM escalation and document-level ACL synchronization.
- Extend the measured BM25 baseline with embeddings, hybrid retrieval, reranking, source freshness and citation-quality evaluation.
- Add production workload identity, operational readiness/health endpoints, rate limiting, audit streaming and approval notifications.
- Implement vendor-backed CRM/support adapters only after client authorization; add webhook signature verification, replay protection and downstream reconciliation.
- Add OpenTelemetry traces, Langfuse-compatible telemetry, SLO dashboards and cost/latency alerting.
- Run threat modeling, load/fault-injection tests, restore/rollback rehearsals, SBOM and vulnerability scanning before any production deployment.
