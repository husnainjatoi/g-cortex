-- Complete course details (owner decision 2026-12-10): every course has an instructor, rooms and a description.
-- Where no official information exists the values are generated; their provenance is recorded so they are never mistaken for
-- verified assignments. Additive only.

-- who assigned the instructor / lecture room / lab room: the academic office ('registrar') or the generator ('synthetic')
ALTER TABLE courses ADD COLUMN IF NOT EXISTS staffing_source VARCHAR(10) CHECK (staffing_source IN ('registrar', 'synthetic'));
UPDATE courses SET staffing_source = CASE WHEN instructor_verified THEN 'registrar' ELSE 'synthetic' END
WHERE instructor IS NOT NULL AND staffing_source IS NULL;

-- where the description comes from: an official GIKI document, the team seed data, a generated default, or an administrator
ALTER TABLE courses ADD COLUMN IF NOT EXISTS description_source VARCHAR(10) CHECK (description_source IN ('official', 'seed', 'generated', 'admin'));
UPDATE courses SET description_source = 'seed' WHERE origin = 'manual' AND description IS NOT NULL AND description_source IS NULL;
