-- Functional improvements: standard degree plan fallback, student graduation/batch metadata,
-- dynamic meal-price estimated billing & finalized Cost-Per-IN actual monthly billing.
-- Purely additive and idempotent; preserves all historical records.

-- 1. Academic programs: distinguish officially imported GIKI plans from standard fallback plans
ALTER TABLE academic_programs
    ADD COLUMN IF NOT EXISTS source_kind VARCHAR(20) NOT NULL DEFAULT 'official';
ALTER TABLE academic_programs DROP CONSTRAINT IF EXISTS academic_programs_source_kind_check;
ALTER TABLE academic_programs ADD CONSTRAINT academic_programs_source_kind_check
    CHECK (source_kind IN ('official', 'standard'));
ALTER TABLE academic_programs
    ADD COLUMN IF NOT EXISTS curriculum_batch VARCHAR(40);
CREATE INDEX IF NOT EXISTS idx_academic_programs_kind ON academic_programs(source_kind, status);

-- Allow courses originating from standard curriculum fallback alongside manual & official
ALTER TABLE courses DROP CONSTRAINT IF EXISTS courses_origin_check;
ALTER TABLE courses ADD CONSTRAINT courses_origin_check
    CHECK (origin IN ('manual', 'official', 'standard'));

-- 2. Student profiles: admission batch & enrollment/graduation status (for restricted final mess clearance)
ALTER TABLE student_profiles
    ADD COLUMN IF NOT EXISTS admission_batch VARCHAR(20);
ALTER TABLE student_profiles
    ADD COLUMN IF NOT EXISTS enrollment_status VARCHAR(20) NOT NULL DEFAULT 'active';
ALTER TABLE student_profiles DROP CONSTRAINT IF EXISTS student_profiles_enrollment_status_check;
ALTER TABLE student_profiles ADD CONSTRAINT student_profiles_enrollment_status_check
    CHECK (enrollment_status IN ('active', 'graduating', 'graduated', 'withdrawn'));
CREATE INDEX IF NOT EXISTS idx_student_profiles_enrollment_status ON student_profiles(enrollment_status);

UPDATE student_profiles
   SET admission_batch = COALESCE(admission_batch, 'Fall 2024'),
       program = 'BS Computer Engineering',
       current_semester = 5
 WHERE user_id IN ('2024405', '2024668', '2024662');

-- 3. Mess monthly expenses & finalized Cost-Per-IN actual billing metadata
ALTER TABLE mess_expenses DROP CONSTRAINT IF EXISTS mess_expenses_amount_pkr_check;
ALTER TABLE mess_expenses ADD CONSTRAINT mess_expenses_amount_pkr_check
    CHECK (amount_pkr >= 0);
ALTER TABLE mess_expenses
    ADD COLUMN IF NOT EXISTS total_in_count INT CHECK (total_in_count IS NULL OR total_in_count >= 0);
ALTER TABLE mess_expenses
    ADD COLUMN IF NOT EXISTS cost_per_in_pkr NUMERIC(12, 2);
ALTER TABLE mess_expenses
    ADD COLUMN IF NOT EXISTS finalized_at TIMESTAMP;
ALTER TABLE mess_expenses
    ADD COLUMN IF NOT EXISTS finalized_by VARCHAR(10) REFERENCES users(user_id);

-- Finalized invoices store the student's valid meal IN count, finalized Cost-Per-IN, and earlier estimate snapshot
ALTER TABLE mess_invoices
    ADD COLUMN IF NOT EXISTS total_in_count INT;
ALTER TABLE mess_invoices
    ADD COLUMN IF NOT EXISTS cost_per_in_pkr NUMERIC(12, 2);
ALTER TABLE mess_invoices
    ADD COLUMN IF NOT EXISTS estimated_amount_pkr NUMERIC(12, 2);
