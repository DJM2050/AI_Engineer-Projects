# Project A — ClientOps AI Intelligence Engineer

## Role objective

Design, implement, evaluate and ship the intelligence layer of ClientOps. The engineer owns the product's AI behavior and the evidence that it works: document understanding, retrieval, agent workflows, model selection, evaluation and reliability.

## Product deliverables

### A1. Document intelligence pipeline
- Ingestion contracts for PDF, DOCX, email text and structured forms.
- Text extraction first; OCR/VLM escalation only when needed.
- Typed Pydantic output schema with field-level provenance and confidence.
- Validation rules, missing-field detection and human review queue.
- Versioned parser/model configuration.

### A2. Grounded knowledge and data agent
- Ingestion and chunking with source IDs, timestamps and ACL metadata.
- Hybrid retrieval (keyword + vector) and reranking.
- Citation-required answers; abstain when evidence is missing or conflicting.
- Read-only SQL tool with schema allowlist, query limits and tenant scope.
- Benchmark against a curated question/answer/evidence set.

### A3. Agent harness
- Typed task contract, explicit state machine and bounded execution budget.
- Separate planner, extractor, verifier and reviewer responsibilities.
- Tool hooks that inspect arguments and block unauthorized calls.
- Retry budget, timeout, cancellation and escalation.
- Human approval before any material external write.
- Complete trace of model, prompt, tool, result, token and cost metadata with sensitive-data redaction.

### A4. ML engineering and model routing
- Establish deterministic and model-based baselines.
- Route by task capability, measured quality, latency, context size and cost.
- Fine-tune a small open-weight model only after an error category is measured and sufficient licensed training data exists.
- Compare base vs tuned model on a frozen holdout set; retain rollback to the prior model.

### A5. Evaluation and release evidence
- Field-level precision/recall/F1 and exact match.
- Retrieval recall@k, citation correctness and groundedness.
- Agent task success, tool-policy violations and abstention quality.
- p50/p95 latency, token usage and cost per successful task.
- Adversarial tests for prompt injection, malformed documents, conflicting evidence and data exfiltration attempts.

## Proposed stack

Python 3.11+, FastAPI, Pydantic v2, PostgreSQL, Qdrant or pgvector, LangGraph, MCP, OpenTelemetry, Langfuse, Docker, GitHub Actions; model adapters for approved Anthropic/OpenAI/Google APIs and open-weight Qwen/DeepSeek where permitted. These are target integrations, not assertions that credentials or hosted services are configured.

## Definition of done

- Reproducible local environment and CI.
- API and schema documented with OpenAPI.
- Unit, integration, contract and adversarial tests.
- Frozen benchmark split and published baseline/delta report.
- Model/prompt/data lineage recorded.
- Cost, latency and quality thresholds defined before release.
- No external side effect without separately verified authorization.

## Demonstration scenario

Given a synthetic customer onboarding packet, extract the customer reference, request type and contact details; cite the exact source spans; identify missing or conflicting fields; retrieve the relevant policy; recommend a next step; and produce a typed action proposal. The system must abstain or route to human review when required evidence is missing.
