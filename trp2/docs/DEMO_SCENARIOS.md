# B2B Demo Scenarios

All data in these scenarios must be synthetic.

## Scenario 1 — New customer onboarding

**Input:** A new customer submits a form and onboarding document with account reference, requested plan, administrator email and target go-live date.

**Expected system behavior:**
1. Validate source type, schema version and required fields.
2. Extract fields with provenance and confidence.
3. Flag missing or contradictory values for human review.
4. Retrieve the onboarding checklist and cite relevant policy sections.
5. Create an action proposal for CRM and onboarding-ticket updates.
6. Wait for a named human approval before any external write.

**Evidence:** extraction JSON, source references, review reason, event history and approval audit record.

## Scenario 2 — Support SLA triage

**Input:** Synthetic support ticket with account ID, priority, creation time and product area.

**Expected behavior:** enrich from authorized mock account context, calculate SLA deadline, retrieve relevant runbook, recommend routing and state uncertainty. Do not invent a root cause.

**Metrics:** priority agreement, routing accuracy, citation correctness and time-to-triage.

## Scenario 3 — Account health review

**Input:** Normalized product adoption, ticket, onboarding and billing signals.

**Expected behavior:** produce an explainable rule-based score, list exact reason codes and identify data-quality gaps. The score is a prioritization heuristic, not a churn probability or autonomous commercial decision.

**Metrics:** reviewer agreement, missing-data rate and false-alert rate on a labeled synthetic set.

## Scenario 4 — Integration outage and replay

**Input:** Duplicate webhook delivery followed by a mock connector timeout.

**Expected behavior:** idempotency prevents duplicate state changes; bounded retries and dead-letter handling preserve the event; operators can inspect correlation IDs and replay safely.

**Metrics:** duplicate side-effect count (target zero), recovery time and event loss (target zero in test harness).

## Scenario 5 — Schema drift

**Input:** A mock CRM changes a field name or enum value.

**Expected behavior:** contract test fails before release; incompatible events are quarantined; impact report identifies affected adapter, read model and benchmark fixtures.
