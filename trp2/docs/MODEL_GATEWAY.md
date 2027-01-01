# Provider-neutral model gateway

## Purpose

`src/clientops/model_gateway.py` defines a provider port and a controlled invocation boundary.
It does not contain a vendor API client or make network calls. The current tests use an injected
synthetic provider.

## Controls

- Only explicitly configured model routes are callable.
- The authenticated principal must hold `model:invoke` and match the request tenant and subject.
- Each route declares provider, input/output price per million tokens, context limit and permitted
  data classifications.
- Each request declares estimated input tokens, output-token ceiling, maximum cost, classification
  and trace ID.
- Estimated context and cost are checked before provider invocation.
- `BudgetedModelGateway` reserves the tenant's current UTC-month budget before inference and settles actual usage afterward.
- Duplicate pending trace IDs are blocked to prevent a retry from invoking a provider twice.
- Actual provider usage is validated and cost is calculated after invocation.
- If actual cost exceeds the request budget, the result is returned with
  `usage.budget_exceeded = true`; the caller must stop subsequent calls and surface the overrun.

## Data classification

The baseline classifications are public, internal, confidential and restricted. Routes must
explicitly allow each classification. The default test route allows public and internal only.
Do not assume that route allowlisting alone satisfies a client's privacy or residency policy.

## Limitations

- No OpenAI, Anthropic, Azure OpenAI or local model adapter is wired.
- No tokenizer is bundled; callers supply a conservative token estimate.
- The monthly PostgreSQL reservation and append-only usage ledger are integrated through `BudgetedModelGateway`; callers must use this wrapper for every billable invocation. `ModelBackedRecommender` is not automatically wrapped.
- Actual cost overrun can only be detected after a provider has already served the request. Ambiguous provider outcomes and invalid usage retain the reservation for reconciliation; only an explicit `ModelProviderRejected` signal releases immediately.
- The default redactor covers common email, bearer, AWS/GitHub token and private-key patterns; it
  is not a full DLP system. Phone numbers, client-specific identifiers and contextual PII require
  a client-approved DLP policy. Direct ModelGateway callers must redact their own prompts.
- Provider retention terms, region pinning and content-safety review remain integration gates.
- Model output is untrusted and must pass schema, evidence and policy validation before any action.

## Extension path

Implement vendor adapters behind `ModelProvider`, add provider-specific tokenization and retry
semantics, and route every invocation through `BudgetedModelGateway`. `src/clientops/model_recommender.py` now provides a JSON-constrained recommender port that calls
the gateway, applies baseline pattern redaction to request/evidence text, omits source URIs from
prompts, rejects malformed or incomplete output, and fails closed on actual cost overrun.
The LangGraph recommender node can use this adapter; its output still passes through evidence
verification and the existing action policy. Never let the model select an unallowlisted route or authorize a connector call.
