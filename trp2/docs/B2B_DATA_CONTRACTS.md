# B2B Data Contracts — v1

These contracts are public demo specifications. Example identifiers and records are synthetic.

## Canonical entities

### Account

| Field | Type | Required | Notes |
|---|---|---:|---|
| tenant_id | string | yes | Tenant boundary; never inferred from request body alone |
| account_id | string | yes | Stable internal identifier |
| external_ref | string | no | CRM reference |
| name | string | yes | Display name |
| segment | enum | yes | startup, smb, mid_market, enterprise |
| lifecycle | enum | yes | onboarding, active, at_risk, churned |
| renewal_date | date | no | Contract renewal date |
| owner_id | string | no | Assigned CSM |

### Customer signal

| Field | Type | Required | Notes |
|---|---|---:|---|
| signal_id | string | yes | Globally unique event ID |
| tenant_id | string | yes | Tenant scope |
| account_id | string | yes | Account scope |
| signal_type | enum | yes | adoption, ticket, onboarding, billing |
| occurred_at | RFC3339 timestamp | yes | Event time |
| source_system | string | yes | Origin system |
| source_ref | string | no | Source record reference |
| payload | object | yes | Type-specific validated payload |
| schema_version | string | yes | e.g. 1.0 |

## Example signal

```json
{
  "signal_id": "sig_demo_001",
  "tenant_id": "tenant_demo",
  "account_id": "acct_demo_001",
  "signal_type": "ticket",
  "occurred_at": "2027-01-01T09:00:00Z",
  "source_system": "mock_support",
  "source_ref": "ticket_demo_001",
  "schema_version": "1.0",
  "payload": {
    "priority": "high",
    "status": "open",
    "days_open": 5,
    "sla_due_hours": 8
  }
}
```

## Contract governance

- Additive optional fields are backward compatible when defaults are explicit.
- Removing or changing a field's meaning requires a major schema version.
- Consumers reject unknown major versions and quarantine malformed events.
- Every event carries tenant and source provenance.
- Contract tests run against each adapter and schema version.
- Schema changes must include an impact report identifying affected producers, consumers, tables, prompts and benchmark fixtures.
- Never place secrets, full payment-card data or unnecessary sensitive content in event payloads.

## Tenant isolation

Tenant context must come from authenticated identity or a trusted gateway claim. It must not be accepted as an untrusted caller-controlled filter. Database queries and connector operations must apply tenant scope server-side.
