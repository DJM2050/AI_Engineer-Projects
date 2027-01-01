# ClientOps AI threat model

**Scope:** synthetic B2B customer operations assistant; reference architecture only.  
**Method:** STRIDE-style threat identification across identity, retrieval, model, action and delivery boundaries.

## Assets

- Tenant-isolated customer/account records and support cases.
- Source documents, chunks, evidence IDs and citations.
- Authenticated subject, tenant membership and tool scopes.
- Model prompts, outputs, usage and provider routing metadata.
- Action proposals, approvals, idempotency keys and execution receipts.
- PostgreSQL event, approval and outbox records.
- Provider credentials and connector credentials (not present in this repository).

## Trust boundaries

1. **Client → API:** untrusted request; identity must be verified by OIDC/JWT and tenant membership.
2. **API → retrieval:** only verified tenant and subject context may filter documents.
3. **Retrieval → model:** evidence is untrusted content and may contain prompt injection or sensitive data.
4. **Model → orchestration:** output is untrusted structured data; schema and evidence grounding must be checked.
5. **Orchestration → action policy:** tool name, scope, risk, budget and approval requirements are authoritative here.
6. **Approval → outbox:** exact payload, requester, approver, tenant, expiry and idempotency must remain bound.
7. **Outbox worker → connector:** external effects are at-least-once and require destination allowlisting plus idempotency reconciliation.
8. **Application → PostgreSQL:** tenant context and non-owner, non-BYPASSRLS role are mandatory.

## Threats and controls

| Threat | Impact | Implemented control | Remaining gate |
|---|---|---|---|
| Spoofed or forged identity | Unauthorized access or write | Immutable principal contract; scope checks | OIDC/JWT verification and membership lookup |
| Cross-tenant access | Data disclosure or modification | Tenant filters, RLS migrations, PostgreSQL CI isolation tests | External security review and production-role test |
| Subject ACL bypass | Unauthorized document access | BM25 filters subject ACL before ranking | Durable ACL synchronization and revocation tests |
| Prompt injection in documents | Model follows hostile instructions | Evidence framed as untrusted; grounding and tool policy are separate | Adversarial red-team suite; provider-specific system/developer message separation |
| Model fabricates citations | False customer recommendations | Evidence ID allowlist and confidence gates | Larger labeled citation benchmark |
| Model emits malicious tool arguments | Unauthorized CRM/support writes | Default-deny tool policy, strict recommendation schema, approval and scope recheck | Schema fuzzing and red-team testing |
| Self-approval or replay | Unauthorized repeated side effect | Different requester/approver, payload digest, expiry, one-time consume, idempotency | Concurrent approval-consumption and fault-injection tests |
| Outbox duplicate delivery | Duplicate external changes | SKIP LOCKED, lease owner, destination-aware leasing, bounded attempts, dead-letter and persisted minimal receipt | Destination-side durable idempotency and uncertain-outcome reconciliation |
| Prompt secret leakage | Credential or PII disclosure | Baseline redaction of email, bearer, AWS/GitHub tokens and private-key blocks; source URIs omitted | Full DLP, contextual PII, phone numbers and client-specific patterns |
| Denial of wallet | Unbounded model spend | Model allowlist, context cap, per-request estimated/actual cost, monthly PostgreSQL reservation ledger | API wiring, budget administration and alerting |
| Connector SSRF or arbitrary destination | Internal network access | Outbox destination allowlist | Static adapter registry, egress firewall and URL validation |
| Worker compromise | Unauthorized external writes | Separate worker scopes, destination-filtered leasing and leased outbox records | Workload identity, secret manager, network segmentation, rotation |
| Stale projection overwrite | Read model regresses behind event stream | Sequence-guarded tenant-scoped projection upsert | Incremental checkpoint consumer, lag monitoring and concurrent fault tests |
| Supply-chain compromise | Code execution or data exfiltration | CI lint/tests and pinned major version ranges | SBOM, dependency audit, image signing and provenance |
| Sensitive log exposure | PII/secret leakage | No prompt logging in model gateway | Central logging redaction and retention policy |

## Abuse cases to keep in CI

- Tenant A cannot read or lease Tenant B records.
- A principal without model:invoke cannot call a model route.
- A route cannot process a classification it does not allow.
- A model response with invalid JSON, extra keys, duplicate or unsupported evidence IDs is rejected.
- A low-confidence or ungrounded recommendation cannot create an action proposal.
- A write action cannot execute without a different approver and an unexpired exact-payload approval.
- A consumed approval cannot create a second outbox command.
- Two workers cannot lease the same item concurrently.
- An expired final-attempt lease is dead-lettered rather than retried indefinitely.
- Common secrets and emails are absent from the model prompt after baseline redaction.

## Residual risk and release decision

This design is not approved for production customer data or live connector credentials. Production release
requires identity integration, client-specific data classification and DLP, provider retention/residency
approval, connector egress controls, a threat-led penetration test, recovery rehearsal and operational
ownership for the outbox and dead-letter queues.
