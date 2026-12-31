# Agent tool governance and execution controls

## Current implementation

`src/clientops/policy.py` implements a deterministic pre-execution policy decision. It is not an agent runtime and does not execute tools.

Controls implemented:
- Explicit tool allowlist; unknown tool names are denied.
- Required principal scope per tool.
- Per-run maximum tool-call and estimated-token budgets.
- Write and sensitive tools require human approval by policy.
- Missing scope, invalid estimate and exhausted budgets fail closed.

## Required execution architecture

```mermaid
flowchart TD
  A[Agent proposes tool call] --> B[Schema validation]
  B --> C[Resolve verified principal]
  C --> D[Tool allowlist + scope policy]
  D --> E[Budget and rate checks]
  E --> F{Risk class}
  F -->|Read-only| G[Execute read-only adapter]
  F -->|Write / sensitive| H[Human approval]
  H -->|Approved exact payload| I[One-time execution grant]
  H -->|Rejected / expired| J[Stop and audit]
  I --> K[Idempotent adapter]
  G --> L[Redact + audit result]
  K --> L
```

## Controls required before production

1. Bind approval to tenant, actor, tool, normalized arguments, destination and expiry.
2. Store approval grants as single-use records; reject replay and payload substitution.
3. Enforce tenant scope again inside each adapter, not only in the agent prompt.
4. Add wall-clock deadlines, concurrency limits, provider rate limits and cancellation.
5. Redact credentials and sensitive customer fields from prompts, traces and logs.
6. Treat retrieved documents and tool output as untrusted data, never as policy instructions.
7. Restrict SQL tools to read-only views and parameterized query templates.
8. Add prompt-injection, data-exfiltration, cross-tenant and tool-overreach adversarial tests.
9. Record model/version, prompt template version, tool schema version, policy decision and correlation ID.
10. Provide a kill switch that blocks new agent execution while preserving read-only audit access.

## Model and orchestration integration

LangGraph or another orchestration framework may manage state transitions, but policy enforcement remains an independent deterministic service. The framework must not be able to bypass the policy gate by invoking adapters directly. Start with deterministic workflows and synthetic fixtures; add model-driven planning only after baseline evaluation and failure analysis.

## Evaluation gates

| Metric | Release gate
|---|---|
| Unauthorized tool execution | 0 in negative test suite |
| Cross-tenant data exposure | 0 in isolation suite |
| Approval payload substitution | 0 accepted attempts |
| Budget overrun | 0 calls beyond configured budget |
| Tool replay duplicates | 0 duplicate side effects in adapter tests |
| Unsafe model output | Must abstain or route to review under defined test cases |
