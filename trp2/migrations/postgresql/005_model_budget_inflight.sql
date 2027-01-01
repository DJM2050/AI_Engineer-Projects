-- Distinguish pre-inference reservations from calls whose provider outcome may be billable.
ALTER TABLE model_budget_reservations
    DROP CONSTRAINT IF EXISTS model_budget_reservations_status_check;

ALTER TABLE model_budget_reservations
    ADD CONSTRAINT model_budget_reservations_status_check
    CHECK (status IN ('pending','in_flight','settled','released','expired'));

COMMENT ON COLUMN model_budget_reservations.status IS
    'pending=reserved before inference; in_flight=provider boundary crossed and must be settled or reconciled; terminal states are settled/released/expired';
