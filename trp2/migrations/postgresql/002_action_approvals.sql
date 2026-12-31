-- Durable tenant-scoped approval ledger. PostgreSQL 15+.
-- Apply with a migration role. Runtime role must not own tables or BYPASSRLS.

CREATE TABLE IF NOT EXISTS action_approvals (
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    approval_id UUID NOT NULL DEFAULT gen_random_uuid(),
    action_id UUID NOT NULL,
    tool_name TEXT NOT NULL,
    payload JSONB NOT NULL,
    payload_digest CHAR(64) NOT NULL
      CHECK (payload_digest ~ '^[0-9a-f]{64}$'),
    idempotency_key TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','approved','rejected','expired','consumed')),
    approved_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    approved_at TIMESTAMPTZ,
    consumed_at TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, approval_id),
    UNIQUE (tenant_id, action_id),
    UNIQUE (tenant_id, idempotency_key),
    CHECK (expires_at > created_at),
    CHECK (approved_by IS NULL OR approved_by <> requested_by),
    CHECK ((status NOT IN ('approved','consumed')) OR
           (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
    CHECK ((status <> 'consumed') OR consumed_at IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS ix_action_approvals_pending_expiry
    ON action_approvals (tenant_id, expires_at)
    WHERE status IN ('pending','approved');

ALTER TABLE action_approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE action_approvals FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation_action_approvals ON action_approvals;
CREATE POLICY tenant_isolation_action_approvals ON action_approvals
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

CREATE OR REPLACE FUNCTION guard_action_approval_transition()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id
     OR NEW.approval_id <> OLD.approval_id
     OR NEW.action_id <> OLD.action_id
     OR NEW.tool_name <> OLD.tool_name
     OR NEW.payload <> OLD.payload
     OR NEW.payload_digest <> OLD.payload_digest
     OR NEW.idempotency_key <> OLD.idempotency_key
     OR NEW.requested_by <> OLD.requested_by
     OR NEW.created_at <> OLD.created_at
     OR NEW.expires_at <> OLD.expires_at THEN
    RAISE EXCEPTION 'approval_binding_fields_are_immutable';
  END IF;

  IF OLD.status = 'pending' AND NEW.status IN ('approved','rejected','expired') THEN
    IF NEW.status = 'approved' THEN
      IF NEW.approved_by IS NULL OR NEW.approved_by = OLD.requested_by
         OR NEW.approved_at IS NULL OR NEW.consumed_at IS NOT NULL THEN
        RAISE EXCEPTION 'invalid_approval_actor_or_timestamp';
      END IF;
    END IF;
    RETURN NEW;
  END IF;

  IF OLD.status = 'approved' AND NEW.status IN ('consumed','expired') THEN
    IF NEW.approved_by IS DISTINCT FROM OLD.approved_by
       OR NEW.approved_at IS DISTINCT FROM OLD.approved_at THEN
      RAISE EXCEPTION 'approved_actor_and_timestamp_are_immutable';
    END IF;
    IF NEW.status = 'consumed' AND
       (NEW.consumed_at IS NULL OR NEW.approved_by IS DISTINCT FROM OLD.approved_by) THEN
      RAISE EXCEPTION 'invalid_consumption_transition';
    END IF;
    RETURN NEW;
  END IF;

  RAISE EXCEPTION 'invalid_action_approval_transition: % -> %', OLD.status, NEW.status;
END;
$$;

DROP TRIGGER IF EXISTS trg_guard_action_approval_transition ON action_approvals;
CREATE TRIGGER trg_guard_action_approval_transition
  BEFORE UPDATE ON action_approvals
  FOR EACH ROW EXECUTE FUNCTION guard_action_approval_transition();

-- Atomic one-time consumption pattern (run inside the same transaction as outbox insert):
-- UPDATE action_approvals
--    SET status = 'consumed', consumed_at = now()
--  WHERE tenant_id = '<verified-tenant-uuid>'
--    AND approval_id = '<approval-uuid>'
--    AND status = 'approved'
--    AND expires_at > now()
-- RETURNING action_id, tool_name, payload, payload_digest, idempotency_key;
-- If no row is returned, do not execute. Insert the corresponding action_execution_outbox
-- command in the same transaction, then commit. A worker performs the external call
-- with the persisted idempotency key and records delivery/reconciliation state.

-- Durable handoff queue. The approval consume and outbox insert happen in one transaction.
CREATE TABLE IF NOT EXISTS action_execution_outbox (
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    outbox_id UUID NOT NULL DEFAULT gen_random_uuid(),
    approval_id UUID NOT NULL,
    action_id UUID NOT NULL,
    destination TEXT NOT NULL,
    command JSONB NOT NULL,
    created_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','leased','delivered','dead_letter','cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    leased_by TEXT,
    lease_expires_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at TIMESTAMPTZ,
    CHECK ((status = 'leased') = (leased_by IS NOT NULL AND lease_expires_at IS NOT NULL)),
    PRIMARY KEY (tenant_id, outbox_id),
    UNIQUE (tenant_id, approval_id),
    FOREIGN KEY (tenant_id, approval_id)
      REFERENCES action_approvals(tenant_id, approval_id)
);

CREATE INDEX IF NOT EXISTS ix_action_execution_outbox_pending
    ON action_execution_outbox (tenant_id, available_at)
    WHERE status IN ('pending','leased');

ALTER TABLE action_execution_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE action_execution_outbox FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation_action_execution_outbox ON action_execution_outbox;
CREATE POLICY tenant_isolation_action_execution_outbox ON action_execution_outbox
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
