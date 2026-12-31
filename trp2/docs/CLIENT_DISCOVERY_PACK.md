# Client discovery pack — Northstar Services

**Engagement:** ClientOps AI pilot discovery  
**Client:** Northstar Services (fictional reference client)  
**Delivery mode:** Forward-deployed engineering  
**Data posture:** Synthetic by default; production data only after written client authorization and security review.

## 1. Discovery outcomes

The first discovery session must produce five signed-off artifacts:

1. A current-state workflow map with owners, queues, handoffs and exception paths.
2. A system and integration inventory, including owners, environments, APIs, authentication and rate limits.
3. A data contract and classification register, including retention and residency constraints.
4. A baseline KPI definition with an agreed measurement window and source of truth.
5. A pilot boundary, rollback plan and acceptance criteria.

Do not begin live integration until these are reviewed by the client system owner and security/privacy representative.

## 2. Stakeholders and decision rights

| Role | Required contribution | Decision right |
|---|---|---|
| Executive sponsor | Business outcome, risk tolerance, funding | Pilot go/no-go |
| Customer Success lead | Onboarding and account-health workflow | Workflow acceptance |
| Support operations lead | Ticket triage, priority and escalation rules | Support acceptance |
| CRM product owner | Account schema, API and sandbox | CRM integration approval |
| Security/privacy lead | Data classification, identity, retention | Security gate |
| Platform/IT owner | Network, runtime, observability, deployment | Environment approval |
| FDE / technical lead | Discovery, architecture, integration, validation | Technical recommendation |

## 3. Workflow discovery

For each workflow, document:

- Trigger and source channel.
- Required inputs, optional inputs and data owner.
- Current systems of record and read/write boundaries.
- Human roles, approval thresholds and escalation routes.
- Normal path, exception path, retry behavior and service-level target.
- Current volumes, cycle time, rework rate and failure reasons.
- Evidence required to close a case or approve an action.

### Initial B2B workflows

| Workflow | Trigger | AI assistance | Human decision |
|---|---|---|---|
| Customer onboarding | New account / submitted documents | Extract fields, validate completeness, identify missing evidence | Confirm account readiness and approve CRM write |
| Support triage | New support request | Classify topic, summarize, suggest priority and knowledge evidence | Confirm severity and ticket creation |
| Account health | Usage, support and onboarding signals | Explain risk indicators and missing data | Choose intervention; no autonomous churn decision |
| Renewal preparation | Renewal window approaching | Summarize account history and open risks | Approve renewal recommendation and customer outreach |

## 4. System inventory

Capture one row per system and environment.

| Field | Required detail |
|---|---|
| System / product | Name, version and business purpose |
| System owner | Named client role and escalation contact |
| Environment | Sandbox, staging, production; region |
| Data domains | Accounts, contacts, tickets, usage, contracts |
| Interface | REST, GraphQL, webhook, file drop, database |
| Authentication | OIDC, OAuth2 client credentials, mTLS, service account |
| Authorization | Scopes, roles, tenant boundary, field-level restrictions |
| Limits | Rate limit, payload size, timeout, pagination |
| Reliability | SLA, maintenance windows, retry semantics |
| Audit | Correlation IDs, event logs, retention |
| Test access | Sandbox endpoint, synthetic tenant, test identities |

## 5. Data and security gates

- Classify every field: public, internal, confidential, restricted or regulated.
- Record lawful purpose, data owner, retention, deletion and residency requirements.
- Exclude secrets, credentials and unnecessary personal data from prompts and logs.
- Use synthetic or masked data in development and evaluation.
- Confirm tenant isolation and least-privilege service identities.
- Confirm whether model providers may retain prompts or use data for training.
- Define human review for low-confidence extraction and sensitive recommendations.
- Agree on incident notification, audit access and data-subject request handling.

**Stop condition:** no real customer data, production credentials or outbound write access until the client security/privacy owner explicitly approves the control design.

## 6. Baseline and success metrics

Agree definitions before collecting measurements.

| Metric | Baseline method | Pilot target method |
|---|---|---|
| Median handling time | Timestamped sample of completed cases | Compare equivalent workflow and case mix |
| First-pass completeness | Required fields complete at first submission | Same schema and validation rules |
| Triage agreement | Human-assigned label vs adjudicated reference | Precision/recall by priority class |
| Rework rate | Cases returned for correction | Compare normalized case cohorts |
| Evidence coverage | Recommendations with traceable source evidence | 100% for surfaced recommendations |
| Human override rate | Reviewer changes to proposed output | Segment by workflow and error class |
| Cost per successful case | Model, infra and human-review cost | Include failed/retried cases |

No performance claim should be made from synthetic demos. Pilot results must include sample size, time window, case mix and confidence intervals where appropriate.

## 7. Pilot boundary and release gates

**Recommended pilot:** one workflow, one client team, one sandbox tenant, read-only retrieval plus approval-gated writes.

1. Discovery sign-off — workflow, owners, data contract and baseline agreed.
2. Sandbox readiness — identities, test data, API access and rate limits verified.
3. Shadow mode — compare AI recommendations with human decisions; no external writes.
4. Controlled action mode — enable one low-risk write with explicit human approval.
5. Acceptance — client verifies functional, security, reliability and operational criteria.
6. Handover — runbook, ownership, alert routing, rollback and training complete.

## 8. Exit criteria

- All required workflow and data owners are identified.
- Data classification and retention are approved.
- Integration contracts and failure behavior are documented.
- No critical tenant-isolation or authorization finding remains open.
- Evaluation results are reproducible and reviewed by the client.
- Rollback has been rehearsed in the target environment.
- Support owner and escalation path are accepted.
- Client signs the pilot acceptance record.

## 9. Decisions log

Record each decision with date, owner, rationale, alternatives, impact and review date. Open questions remain explicit; do not convert assumptions into requirements without owner confirmation.
