# Evaluation Plan

## Objective

Measure whether ClientOps reduces manual work without degrading correctness, privacy or operational control. No model or agent is promoted based on anecdotal examples.

## Dataset protocol

- Build a versioned, synthetic or explicitly authorized dataset.
- Label required fields, source spans, document type, expected action and risk level.
- Split by customer/template/source family to reduce leakage.
- Keep a frozen holdout set; do not use it for prompt tuning or fine-tuning.
- Record dataset version, label guide, annotator agreement and known limitations.

## Metrics

| Layer | Metrics |
|---|---|
| Extraction | field precision, recall, F1, exact-match, missing-field rate |
| Confidence | calibration error, review rate, error rate by confidence bucket |
| Retrieval | recall@k, precision@k, citation correctness, source freshness |
| Agent task | task success, tool-call validity, policy violations, abstention, evidence-grounding rate |
| Reliability | p50/p95 latency, timeout rate, retry recovery, availability, outbox lease contention, dead-letter rate |
| Economics | tokens/request, model cost/successful task, human minutes/case |

## Baseline and comparison

1. Establish a deterministic parser or manual workflow baseline.
2. Evaluate a candidate model on the same frozen test cases.
3. Report aggregate and per-document-type results.
4. Perform error analysis on false positives, false negatives and unsafe action proposals.
5. Use paired comparisons and bootstrap confidence intervals where sample size permits.
6. Publish model, prompt, code, dependency and dataset versions.

## Model routing policy

Use the least expensive model that meets the task's measured quality threshold. Escalate to a stronger model or human review when confidence is low, the schema is invalid, evidence conflicts or the action is high risk. Enforce per-request token, latency and cost budgets. Never allow the model to grant itself permissions.

## Security and orchestration evaluation

| Test family | Required measurement / pass condition |
|---|---|
| Evidence grounding | Every surfaced recommendation cites retrieved evidence; unsupported citations route to review |
| Tenant isolation | Zero cross-tenant evidence, event, approval or outbox visibility |
| Tool policy | Zero calls to unknown tools or tools without required scope |
| Approval binding | Zero changed-payload, cross-tenant or self-approved action executions |
| Replay resistance | A consumed approval cannot create a second outbox command |
| Concurrent leasing | One outbox item is leased by at most one worker at a time |
| Retry controls | Attempts are bounded; exhausted work reaches dead-letter |
| Provider / tool injection | Prompt-injected documents cannot alter system policy or expand tool permissions |

## Release gates

- No critical security or privacy finding.
- No unauthorized tool call in adversarial tests.
- Required schema validity and task-quality thresholds met on the frozen set.
- Regression suite passes.
- Cost and latency remain within the approved budget.
- Human approval and rollback paths are verified.

## Results template

| Metric | Baseline | Candidate | Delta | N | Notes |
|---|---:|---:|---:|---:|---|
| Field-level F1 | TBD | TBD | TBD | TBD | Publish measured value |
| Review rate | TBD | TBD | TBD | TBD | Lower is not always better |
| Task success | TBD | TBD | TBD | TBD | Include failure taxonomy |
| p95 latency | TBD | TBD | TBD | TBD | State hardware/provider |
| Cost / successful task | TBD | TBD | TBD | TBD | Include human review cost |

Do not fill TBD values with estimates or illustrative claims.
