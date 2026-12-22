-- 019: Additive performance indexes for hot portal & admin query patterns.
-- Strictly non-destructive and idempotent.

CREATE INDEX IF NOT EXISTS idx_mess_ledger_date_status
    ON mess_ledger (meal_date, status);

CREATE INDEX IF NOT EXISTS idx_enrollments_user_term_status
    ON enrollments (user_id, term, status);

CREATE INDEX IF NOT EXISTS idx_bookings_user_start
    ON bookings (user_id, start_ts);

CREATE INDEX IF NOT EXISTS idx_bookings_source_start
    ON bookings (source, start_ts);

CREATE INDEX IF NOT EXISTS idx_requisitions_applicant_created
    ON society_requisitions (applicant_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_requisitions_status
    ON society_requisitions (status);

CREATE INDEX IF NOT EXISTS idx_audit_log_actor_at
    ON audit_log (actor_id, at DESC);

CREATE INDEX IF NOT EXISTS idx_audit_log_at
    ON audit_log (at DESC);
