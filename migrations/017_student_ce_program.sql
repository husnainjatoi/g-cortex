-- Update the three seeded student accounts from BS Computer Science (BSCS) to BS Computer Engineering (BSCE).

UPDATE student_profiles
SET program = 'BS Computer Engineering',
    program_id = COALESCE(
        (SELECT program_id FROM academic_programs WHERE code = 'BSCE' LIMIT 1),
        program_id
    )
WHERE user_id IN ('2024405', '2024668', '2024662');

-- Clear any stale in-progress curriculum markers from BSCS so BSCE progress is clean.
DELETE FROM student_course_progress
WHERE user_id IN ('2024405', '2024668', '2024662')
  AND program_course_id IN (
      SELECT pc.id
      FROM program_courses pc
      JOIN academic_programs ap ON ap.program_id = pc.program_id
      WHERE ap.code = 'BSCS'
  );
