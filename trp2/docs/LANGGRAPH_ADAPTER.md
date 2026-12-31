# Optional LangGraph adapter

## Purpose

`src/clientops/langgraph_adapter.py` maps the existing evidence-first workflow contract into a
LangGraph `StateGraph`. It provides explicit retrieval, recommendation verification, review and
approval-proposal nodes.

The graph does not call a language model. The retriever and recommender are injected ports, and
the current demo uses deterministic implementations. This isolates graph orchestration from
provider choice and keeps the existing policy service authoritative.

## Security boundary

- Evidence tenant ownership and source-confidence checks occur before recommendation.
- Recommendation evidence IDs must refer to retrieved evidence.
- Missing or low-confidence evidence routes to review.
- Write recommendations call `ActionRuntime.prepare`; they do not execute connectors.
- Tool allowlist, scopes and budgets remain enforced by `ActionRuntime`.
- The graph cannot approve its own write action or bypass the separate approval step.

## Installation and usage

Install the optional dependency:

```bash
python -m pip install -e ".[agent]"
```

Build a workflow with an existing `ActionRuntime`:

```python
from clientops.langgraph_adapter import build_langgraph_workflow

graph = build_langgraph_workflow(action_runtime)
result = graph.invoke({
    "principal": authenticated_principal,
    "case_id": "CASE-001",
    "request": "Assess customer onboarding readiness",
    "retriever": retriever,
    "recommender": recommender,
    "budget": execution_budget,
    "estimated_tokens": 250,
})
```

## Current limitations

- No LLM node or provider adapter is included.
- Confidence thresholds are fixed to the current baseline values in the graph adapter.
- Durable approval and outbox services are not wired into the graph or API.
- Human approval is handled outside the graph through the action runtime.
- Production checkpoint persistence, interrupt/resume, tracing and concurrency tests remain future work.

The optional adapter is tested in CI using synthetic evidence and mock tool definitions.
