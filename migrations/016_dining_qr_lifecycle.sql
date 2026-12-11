-- Round 4: dining QR lifecycle. Additive only; existing ledger and redemption rows are kept.
--
-- A student's QR for one meal (student, date, meal) is an *issuance* identified by a random token id carried in the
-- payload next to the unchanged HMAC-SHA1 TOTP code. Regenerating supersedes the active issuance (its token stops
-- working); a successful scan marks it redeemed, after which no new issuance can be created for that meal.

CREATE TABLE IF NOT EXISTS mess_qr_issuances (
    issuance_id   BIGSERIAL PRIMARY KEY,
    user_id       VARCHAR(10) NOT NULL REFERENCES users(user_id),
    meal_date     DATE        NOT NULL,
    meal          VARCHAR(20) NOT NULL CHECK (meal IN ('breakfast', 'lunch', 'dinner')),
    token_id      VARCHAR(32) NOT NULL UNIQUE,
    status        VARCHAR(12) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'superseded', 'redeemed')),
    issued_at     TIMESTAMP   NOT NULL DEFAULT now(),
    closed_at     TIMESTAMP,
    entry_id      INTEGER UNIQUE REFERENCES mess_ledger(entry_id),
    CHECK ((status = 'active') = (closed_at IS NULL)),
    CHECK ((status = 'redeemed') = (entry_id IS NOT NULL))
);
-- At most one usable QR and at most one redeemed QR per student and meal.
CREATE UNIQUE INDEX IF NOT EXISTS uq_qr_issuance_active   ON mess_qr_issuances (user_id, meal_date, meal) WHERE status = 'active';
CREATE UNIQUE INDEX IF NOT EXISTS uq_qr_issuance_redeemed ON mess_qr_issuances (user_id, meal_date, meal) WHERE status = 'redeemed';

-- Reconcile the withdrawn 010 (present only in the dev DB) and link redemptions to the issuance and date.
ALTER TABLE mess_qr_redemptions ADD COLUMN IF NOT EXISTS qr_id VARCHAR(32);
ALTER TABLE mess_qr_redemptions ADD COLUMN IF NOT EXISTS entry_id INTEGER;
ALTER TABLE mess_qr_redemptions ADD COLUMN IF NOT EXISTS meal_date DATE;
ALTER TABLE mess_qr_redemptions ADD COLUMN IF NOT EXISTS issuance_id BIGINT REFERENCES mess_qr_issuances(issuance_id);
DO $$ BEGIN
  ALTER TABLE mess_qr_redemptions ADD CONSTRAINT mess_qr_redemptions_qr_id_key UNIQUE (qr_id);
EXCEPTION WHEN duplicate_object OR duplicate_table THEN NULL; END $$;
DO $$ BEGIN
  ALTER TABLE mess_qr_redemptions ADD CONSTRAINT mess_qr_redemptions_entry_id_key UNIQUE (entry_id);
EXCEPTION WHEN duplicate_object OR duplicate_table THEN NULL; END $$;
DO $$ BEGIN
  ALTER TABLE mess_qr_redemptions ADD CONSTRAINT mess_qr_redemptions_entry_id_fkey FOREIGN KEY (entry_id) REFERENCES mess_ledger(entry_id);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
CREATE UNIQUE INDEX IF NOT EXISTS uq_qr_redemption_issuance ON mess_qr_redemptions (issuance_id) WHERE issuance_id IS NOT NULL;
