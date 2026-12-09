-- Round 2: official grading scale, repeat attempts, provenance of academic records, provenance of term offerings.
-- Additive: no existing grade, term or course value is changed here.

-- 1. Repeat attempts (Student Handbook 3.9.7 / UG Prospectus 2025: every attempt stays on the transcript, only the latest counts in the CGPA).
ALTER TABLE course_history ADD COLUMN IF NOT EXISTS attempt SMALLINT NOT NULL DEFAULT 1 CHECK (attempt BETWEEN 1 AND 9);
ALTER TABLE course_history DROP CONSTRAINT IF EXISTS course_history_pkey;
ALTER TABLE course_history ADD CONSTRAINT course_history_pkey PRIMARY KEY (user_id, course_code, attempt);
ALTER TABLE course_history ADD COLUMN IF NOT EXISTS recorded_at TIMESTAMP NOT NULL DEFAULT now();

-- 2. Provenance: 'registrar' = recorded by the institution (default for anything entered through the portal),
--    'seed' = team-authored reference rows (app/seed_portal.py), 'synthetic' = generated test records (app/seed_academic.py).
ALTER TABLE course_history ADD COLUMN IF NOT EXISTS source VARCHAR(10) NOT NULL DEFAULT 'registrar'
    CHECK (source IN ('registrar', 'seed', 'synthetic'));
UPDATE course_history SET source = 'synthetic' WHERE term = 'Demo assumption' AND grade = 'P';
UPDATE course_history h SET source = 'seed'
FROM (VALUES ('2024405','CS101','A'), ('2024405','CS102','A-'), ('2024405','CS201','B+'), ('2024405','CS232','B'), ('2024405','MT101','A'), ('2024405','HU101','B+'),
             ('2024668','CS101','B+'), ('2024668','CS102','A'), ('2024668','MT101','B'),
             ('2024662','CS101','A'), ('2024662','CS102','A'), ('2024662','CS201','A-'), ('2024662','CS232','B+'), ('2024662','CS271','B'),
             ('2024662','MT101','B+'), ('2024662','MT201','A-'), ('2024662','HU101','A')) AS s(u, c, g)
WHERE h.user_id = s.u AND h.course_code = s.c AND h.grade = s.g AND h.term = 'Previous';

-- 3. Official grading scale (A … D, F; W withdrawn, I incomplete, E exempt; P for pass/fail courses such as summer training).
ALTER TABLE course_history ADD CONSTRAINT course_history_grade_check
    CHECK (grade IN ('A','A-','B+','B','B-','C+','C','C-','D+','D','F','W','I','E','P'));

-- 4. Term offerings: rooms, and whether the schedule/instructor came from the institution or was generated for testing.
ALTER TABLE courses ALTER COLUMN slot TYPE VARCHAR(60);
ALTER TABLE courses ALTER COLUMN lab_slot TYPE VARCHAR(60);
ALTER TABLE courses ADD COLUMN IF NOT EXISTS room VARCHAR(60);
ALTER TABLE courses ADD COLUMN IF NOT EXISTS lab_room VARCHAR(60);
ALTER TABLE courses ADD COLUMN IF NOT EXISTS offering_source VARCHAR(10) CHECK (offering_source IN ('registrar', 'synthetic'));
ALTER TABLE courses ADD COLUMN IF NOT EXISTS instructor_verified BOOLEAN NOT NULL DEFAULT FALSE;
-- the hand-made offerings seeded by the team (origin 'manual') were never confirmed by the institution
UPDATE courses SET offering_source = 'synthetic' WHERE origin = 'manual' AND NOT catalog_only AND offering_source IS NULL;
