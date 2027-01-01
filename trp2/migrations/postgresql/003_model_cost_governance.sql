-- Tenant-scoped model budget reservation and append-only usage ledger.
CREATE TABLE IF NOT EXISTS tenant_model_budget_periods (
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id),
    period_start DATE NOT NULL,
    budget_limit_usd NUMERIC(18,8) NOT NULL CHECK (budget_limit_usd >= 0),
    committed_cost_usd NUMERIC(18,8) NOT NULL DEFAULT 0 CHECK (committed_cost_usd >= 0),
    reserved_cost_usd NUMERIC(18,8) NOT NULL DEFAULT 0 CHECK (reserved_cost_usd >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, period_start),
    CHECK (EXTRACT(DAY FROM period_start) = 1)
);

CREATE TABLE IF NOT EXISTS model_budget_reservations (
    tenant_id UUID NOT NULL,
    reservation_id UUID NOT NULL DEFAULT gen_random_uuid(),
    period_start DATE NOT NULL,
    trace_id TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    reserved_cost_usd NUMERIC(18,8) NOT NULL CHECK (reserved_cost_usd > 0),
    actual_cost_usd NUMERIC(18,8),
    status TEXT NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','settled','released','expired')),
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    settled_at TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, reservation_id),
    UNIQUE (tenant_id, trace_id),
    FOREIGN KEY (tenant_id, period_start)
      REFERENCES tenant_model_budget_periods(tenant_id, period_start),
    CHECK (actual_cost_usd IS NULL OR actual_cost_usd >= 0)
);

CREATE TABLE IF NOT EXISTS model_usage_events (
    tenant_id UUID NOT NULL,
    usage_id UUID NOT NULL DEFAULT gen_random_uuid(),
    reservation_id UUID NOT NULL,
    trace_id TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    model_name TEXT NOT NULL,
    provider_name TEXT NOT NULL,
    data_classification TEXT NOT NULL
      CHECK (data_classification IN ('public','internal','confidential','restricted')),
    input_tokens INTEGER NOT NULL CHECK (input_tokens >= 0),
    output_tokens INTEGER NOT NULL CHECK (output_tokens >= 0),
    cost_usd NUMERIC(18,8) NOT NULL CHECK (cost_usd >= 0),
    budget_exceeded BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, usage_id),
    UNIQUE (tenant_id, trace_id),
    FOREIGN KEY (tenant_id, reservation_id)
      REFERENCES model_budget_reservations(tenant_id, reservation_id)
);

CREATE INDEX IF NOT EXISTS ix_model_budget_reservations_pending
    ON model_budget_reservations (tenant_id, period_start, expires_at)
    WHERE status = 'pending';

CREATE INDEX IF NOT EXISTS ix_model_usage_events_period
    ON model_usage_events (tenant_id, created_at);

ALTER TABLE tenant_model_budget_periods ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_model_budget_periods FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation_model_budget_periods ON tenant_model_budget_periods;
CREATE POLICY tenant_isolation_model_budget_periods ON tenant_model_budget_periods
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

ALTER TABLE model_budget_reservations ENABLE ROW LEVEL SECURITY;
ALTER TABLE model_budget_reservations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation_model_budget_reservations ON model_budget_reservations;
CREATE POLICY tenant_isolation_model_budget_reservations ON model_budget_reservations
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

ALTER TABLE model_usage_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE model_usage_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation_model_usage_events ON model_usage_events;
CREATE POLICY tenant_isolation_model_usage_events ON model_usage_events
  USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

CREATE OR REPLACE FUNCTION reject_model_usage_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'model_usage_events_are_append_only';
END;
$$;

DROP TRIGGER IF EXISTS trg_model_usage_events_append_only ON model_usage_events;
CREATE TRIGGER trg_model_usage_events_append_only
BEFORE UPDATE OR DELETE ON model_usage_events
FOR EACH ROW EXECUTE FUNCTION reject_model_usage_mutation();
