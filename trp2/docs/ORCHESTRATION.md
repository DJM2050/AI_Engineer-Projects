# Evidence-first orchestration contract

## What is implemented

`src/clientops/orchestration.py` provides a framework-neutral deterministic workflow coordinator.
It accepts injected retrieval and recommendation ports, validates evidence tenant ownership,
checks confidence and evidence references, and creates a policy-gated action proposal when a
write is recommended.

It does **not** call a language model, perform autonomous planning, execute connector writes,
or implement LangGraph. The recommendation engine is an injected port so a future model-backed
implementation can be evaluated without changing the security boundary.

## State progression

```mermaid
stateDiagram-v2
  [*] --> Received
  Received --> NeedsReview: no evidence / low confidence
  Received --> EvidenceValidated: tenant and confidence checks pass
  EvidenceValidated --> NeedsReview: unsupported citations
  EvidenceValidated --> RecommendationReady: read-only recommendation
  EvidenceValidated --> Denied: tool policy rejects write
  EvidenceValidated --> AwaitingApproval: policy allows approval-gated proposal
  AwaitingApproval --> [*]: approval handled by ActionRuntime
  RecommendationReady --> [*]
  NeedsReview --> [*]
  Denied --> [*]
```

## Controls

- Retrieved evidence must belong to the authenticated principal's tenant.
- Evidence and recommendation confidence values must be in the range 0–1.
- A recommendation must cite at least one evidence ID returned by the retriever.
- Missing, low-confidence or ungrounded evidence routes to human review.
- A write recommendation is passed to `ActionRuntime.prepare`; it is not executed.
- Tool allowlist, required scope, call budget and token budget are evaluated before proposal.
- Approval and execution remain separate operations governed by the action runtime.

## Extension contract

An optional LangGraph adapter now maps retrieval, recommendation verification, review and
approval-proposal stages to a `StateGraph`. It still uses deterministic injected ports and does
not perform LLM inference or external writes.

Implement future model and retrieval adapters behind the existing ports:

- Retrieval must apply tenant and document ACL filters before returning evidence.
- Recommenders must return evidence IDs, confidence, concise rationale and a typed action payload.
- Model output is untrusted; schema validation and evidence verification run after inference.
- Add model/version, prompt-template version, retrieval trace and evaluation-set ID to telemetry.
- A LangGraph adapter may orchestrate these stages, but must call the same policy and approval
  services. It must not duplicate or bypass authorization logic.

## Evaluation cases

The current unit tests cover grounded read-only recommendations, no evidence, cross-tenant
evidence, unsupported evidence references, low-confidence evidence and approval-gated write
proposals. A tenant- and subject-ACL-scoped BM25 adapter now implements the retrieval port;
its relevance score remains separate from source-confidence metadata. Production evaluation must add adversarial prompt injection, document ACL leakage,
retrieval poisoning, tool argument tampering, timeout/retry behavior and model abstention.
