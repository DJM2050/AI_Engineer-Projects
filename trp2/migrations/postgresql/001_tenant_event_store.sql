-- PostgreSQL 15+ reference schema for ClientOps multi-tenant persistence.
-- Apply with a migration role. Runtime role must not own tables or bypass RLS.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS tenants (
    tenant_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_key TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Membership registry is populated by an administrative provisioning workflow.
-- A verified subject can resolve only memberships matching its transaction-local subject.
CREATE TABLE IF NOT EXISTS tenant_memberships (
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    subject_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner','admin','member','viewer')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, subject_id)
);
ALTER TABLE tenant_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_memberships FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS subject_membership_lookup ON tenant_memberships;
CREATE POLICY subject_membership_lookup ON tenant_memberships
  FOR SELECT
  USING (subject_id = NULLIF(current_setting('app.subject_id', true), '')
         AND status = 'active');

CREATE TABLE IF NOT EXISTS case_events (
    sequence BIGINT GENERATED ALWAYS AS IDENTITY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    event_id UUID NOT NULL,
    case_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL,
    idempotency_key TEXT NOT NULL,
    correlation_id UUID,
    actor_id TEXT NOT NULL,
    schema_version SMALLINT NOT NULL DEFAULT 1,
    PRIMARY KEY (tenant_id, sequence),
    CONSTRAINT uq_case_event_id UNIQUE (tenant_id, event_id),
    CONSTRAINT uq_case_idempotency UNIQUE (tenant_id, idempotency_key),
    CONSTRAINT ck_case_event_type CHECK (
      event_type IN ('case.created','extraction.completed','action.proposed',
                     'action.approved','action.rejected')
    )
);
CREATE INDEX IF NOT EXISTS ix_case_events_replay
    ON case_events (tenant_id, case_id, sequence);
CREATE INDEX IF NOT EXISTS ix_case_events_occurred
    ON case_events (tenant_id, occurred_at DESC);

-- CQRS read model. It is rebuildable from case_events and is not the audit source.
CREATE TABLE IF NOT EXISTS case_projection (
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    case_id TEXT NOT NULL,
    customer_ref TEXT NOT NULL,
    request_type TEXT NOT NULL,
    status TEXT NOT NULL,
    summary TEXT NOT NULL,
    proposed_action JSONB,
    approval_id TEXT,
    last_event_sequence BIGINT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, case_id)
);

-- Transactional outbox: connector workers consume approved work after commit.
CREATE TABLE IF NOT EXISTS integration_outbox (
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    outbox_id UUID NOT NULL DEFAULT gen_random_uuid(),
    case_id TEXT NOT NULL,
    event_id UUID NOT NULL,
    destination TEXT NOT NULL,
    command JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','leased','delivered','dead_letter','cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, outbox_id),
    UNIQUE (tenant_id, event_id, destination),
    FOREIGN KEY (tenant_id, event_id) REFERENCES case_events(tenant_id, event_id)
);

-- RLS is fail-closed when the transaction-local tenant context is absent.
ALTER TABLE case_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_events FORCE ROW LEVEL SECURITY;
ALTER TABLE case_projection ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_projection FORCE ROW LEVEL SECURITY;
ALTER TABLE integration_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE integration_outbox FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation_events ON case_events;
CREATE POLICY tenant_isolation_events ON case_events
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
DROP POLICY IF EXISTS tenant_isolation_projection ON case_projection;
CREATE POLICY tenant_isolation_projection ON case_projection
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
DROP POLICY IF EXISTS tenant_isolation_outbox ON integration_outbox;
CREATE POLICY tenant_isolation_outbox ON integration_outbox
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

-- Prevent UPDATE/DELETE to preserve the event audit log.
CREATE OR REPLACE FUNCTION reject_case_event_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'case_events is append-only';
END;
$$;
DROP TRIGGER IF EXISTS trg_case_events_append_only ON case_events;
CREATE TRIGGER trg_case_events_append_only
  BEFORE UPDATE OR DELETE ON case_events
  FOR EACH ROW EXECUTE FUNCTION reject_case_event_mutation();

-- During identity resolution, set verified subject context and query active memberships:
-- SELECT set_config('app.subject_id', '<verified-oidc-subject>', true);
-- After resolving an authorized membership, set tenant context for application queries:
-- Every DB transaction must set the authenticated tenant context before queries:
-- SELECT set_config('app.tenant_id', '<verified-tenant-uuid>', true);
-- Use a non-owner runtime role without BYPASSRLS. Never trust a raw request header
-- as tenant identity; derive it from verified authentication claims.
