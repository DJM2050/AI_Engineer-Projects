-- Preserve the minimal external receipt for audit and uncertain-outcome reconciliation.
ALTER TABLE action_execution_outbox
    ADD COLUMN IF NOT EXISTS external_receipt JSONB;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_action_outbox_external_receipt_object'
          AND conrelid = 'action_execution_outbox'::regclass
    ) THEN
        ALTER TABLE action_execution_outbox
            ADD CONSTRAINT ck_action_outbox_external_receipt_object
            CHECK (
                external_receipt IS NULL OR jsonb_typeof(external_receipt) = 'object'
            );
    END IF;
END;
$$;
