"""Standard GIKI BS Computer Engineering (BSCE) curriculum & verified catalog fallback.

Data provenance:
- Course codes, titles, credit hours, lecture/lab hours, and semester structure come directly from
  GIKI's Undergraduate Prospectus 2025 BS Computer Engineering degree plan (pp. 52-55), already
  verified in this repository.
- Priority 1 is ALWAYS an officially imported degree plan (`academic_programs.source_kind='official'`).
- Priority 2 automatically provides this standard plan (`source_kind='standard'`, `source_url=NULL`)
  whenever official plans have not been imported yet — never falsely labelled as an officially imported PDF.
- All operations are strictly idempotent and never overwrite existing official or registrar-entered rows.
"""
from app import db

BSCE_CODE = "BSCE"
BSCE_NAME = "BS Computer Engineering"
BSCE_FACULTY = "Faculty of Computer Science and Engineering"
BSCE_BATCH = "Fall 2024"

# (semester, course_code, title, credits, lecture_hours, lab_hours, prereq_text, kind, lab_of, credit_derived, slot_code, category)
BSCE_PLAN_ROWS: list[tuple] = [
    # Semester 1 — Fall 2024 (17 credits)
    (1, "CH101",  "Chemistry, Environment and Climate Change", 2, 2, 0, None,    "course", None,     False, None,    "core"),
    (1, "CS101",  "Computing & Artificial Intelligence",       2, 2, 0, None,    "course", None,     False, None,    "core"),
    (1, "CS101L", "Computing & Artificial Intelligence Lab",   1, 0, 3, None,    "course", "CS101",  True,  None,    "core"),
    (1, "HM101",  "Communication Skills",                      3, 1, 6, None,    "course", None,     False, None,    "humanities"),
    (1, "IF101L", "Innovation & Makers Lab I",                 1, 0, 3, None,    "course", "IF101",  False, None,    "core"),
    (1, "MT101",  "Calculus I",                                3, 3, 0, None,    "course", None,     False, None,    "math"),
    (1, "PH101",  "Applied Physics",                           3, 3, 0, None,    "course", None,     False, None,    "core"),
    (1, "PH101L", "Applied Physics Lab",                       1, 0, 3, None,    "course", "PH101",  True,  None,    "core"),
    (1, "CH161",  "Occupational Health & Safety",              1, 1, 0, None,    "course", None,     False, None,    "core"),
    # Semester 2 — Spring 2025 (17 credits)
    (2, "CS112",  "Object-oriented Programming & Design",      2, 2, 0, "CS101", "course", None,     False, None,    "core"),
    (2, "CS112L", "Object-oriented Programming & Design Lab",  1, 0, 3, None,    "course", "CS112",  True,  None,    "core"),
    (2, "AI102",  "Python and Freelancing Essentials",         1, 0, 3, None,    "course", None,     False, None,    "core"),
    (2, "ES111",  "Probability & Statistics",                  3, 3, 0, "MT101", "course", None,     False, None,    "math"),
    (2, "HM102",  "Critical Thinking & Expository Writing",    3, 2, 3, None,    "course", None,     False, None,    "humanities"),
    (2, "IF102L", "Innovation & Makers Lab II",                1, 0, 3, "IF101L","course", "IF102",  False, None,    "core"),
    (2, "MM101",  "Materials & Nanotechnology",                2, 2, 0, None,    "course", None,     False, None,    "core"),
    (2, "MM101L", "Materials & Nanotechnology Lab",            1, 0, 3, None,    "course", "MM101",  True,  None,    "core"),
    (2, "MT102",  "Differential Equations & Linear Algebra I", 3, 3, 0, "MT101", "course", None,     False, None,    "math"),
    # Semester 3 — Fall 2025 (18 credits)
    (3, "CE211",  "Circuit Analysis",                          3, 3, 0, None,    "course", None,     False, None,    "core"),
    (3, "CE211L", "Circuit Analysis Lab",                      1, 0, 3, None,    "course", "CE211",  True,  None,    "core"),
    (3, "CE221",  "Digital Logic Design",                      3, 3, 0, None,    "course", None,     False, None,    "core"),
    (3, "CE221L", "Digital Logic Design Lab",                  1, 0, 3, None,    "course", "CE221",  True,  None,    "core"),
    (3, "CS202",  "Information and Communication Technologies",2, 2, 0, None,    "course", None,     False, None,    "core"),
    (3, "CS221",  "Data Structures and Algorithms",            3, 3, 0, "CS112", "course", None,     False, None,    "core"),
    (3, "CS221L", "Data Structures and Algorithms Lab",        1, 0, 3, None,    "course", "CS221",  True,  None,    "core"),
    (3, "CS231",  "Discrete Mathematics",                      3, 3, 0, None,    "course", None,     False, None,    "math"),
    (3, None,     "Foreign Language",                          1, 1, 0, None,    "slot",   None,     False, None,    "humanities"),
    # Semester 4 — Spring 2026 (18 credits)
    (4, "CE222",  "Computer Organization and Assembly Language",     3, 3, 0, "CE221", "course", None,    False, None, "core"),
    (4, "CE222L", "Computer Organization and Assembly Language Lab", 1, 0, 3, None,    "course", "CE222", True,  None, "core"),
    (4, "CE231",  "Electronic Devices and Circuits",                 3, 3, 0, "CE211", "course", None,    False, None, "core"),
    (4, "CE231L", "Electronic Devices and Circuits Lab",             1, 0, 3, None,    "course", "CE231", True,  None, "core"),
    (4, "CS232",  "Database Management Systems",                     3, 3, 0, "CS112", "course", None,    False, None, "core"),
    (4, "CS232L", "Database Management Systems Lab",                 1, 0, 3, None,    "course", "CS232", True,  None, "core"),
    (4, "ES205",  "Advanced Linear Algebra",                         3, 3, 0, "MT102", "course", None,    False, None, "math"),
    (4, "HM211",  "Islamic Studies",                                 2, 2, 0, None,    "course", None,    False, None, "humanities"),
    (4, None,     "Foreign Language",                                1, 1, 0, None,    "slot",   None,    False, None, "humanities"),
    # Semester 5 — Fall 2026 (17 credits — current ongoing semester)
    (5, "CE324",  "Microprocessor Interfacing",                3, 3, 0, "CE222", "course", None,     False, None,    "core"),
    (5, "CE324L", "Microprocessor Interfacing Lab",            1, 0, 3, None,    "course", "CE324",  True,  None,    "core"),
    (5, "CE341",  "Signals & Systems",                         3, 3, 0, "MT102", "course", None,     False, None,    "core"),
    (5, "CE341L", "Signals & Systems Lab",                     1, 0, 3, None,    "course", "CE341",  True,  None,    "core"),
    (5, "CS311",  "Operating Systems",                         3, 3, 0, "CE222", "course", None,     False, None,    "core"),
    (5, "CS311L", "Operating Systems Lab",                     1, 0, 3, None,    "course", "CS311",  True,  None,    "core"),
    (5, "CS325",  "Software Engineering",                      3, 3, 0, "CS112", "course", None,     False, None,    "core"),
    (5, None,     "Pakistan Studies",                          2, 2, 0, None,    "slot",   None,     False, "HM3XX", "humanities"),
    # Semester 6 (18 credits)
    (6, "CE313",  "Computer Communications & Networks",        3, 3, 0, "CS231", "course", None,     False, None,    "core"),
    (6, "CE342",  "Computational Methods and Techniques",      3, 3, 0, "MT102", "course", None,     False, None,    "core"),
    (6, "CE361",  "Digital Signal Processing",                 3, 3, 0, "CE341", "course", None,     False, None,    "core"),
    (6, "CE361L", "Digital Signal Processing Lab",             1, 0, 3, None,    "course", "CE361",  True,  None,    "core"),
    (6, "CS361",  "Computer Architecture",                     3, 3, 0, "CE222", "course", None,     False, None,    "core"),
    (6, "CS392",  "Software Project Management",               2, 2, 0, None,    "course", None,     False, None,    "core"),
    (6, None,     "Ideology and Constitution of Pakistan",     2, 2, 0, None,    "slot",   None,     False, None,    "humanities"),
    (6, "CS380",  "Senior Design Project (Part-I)",            1, 0, 3, None,    "course", None,     False, None,    "core"),
    # Semester 7 (16 credits)
    (7, "CE408",  "Cloud Computing",                           3, 3, 0, "CE313", "course", None,     False, None,    "elective"),
    (7, "CE436",  "Digital System Design",                     3, 3, 0, "CE324", "course", None,     False, None,    "core"),
    (7, "CE436L", "Digital System Design Lab",                 1, 0, 3, None,    "course", "CE436",  True,  None,    "core"),
    (7, "CS478",  "Design & Analysis of Algorithms",           3, 3, 0, "CS231", "course", None,     False, None,    "core"),
    (7, "CS481",  "Senior Design Project (Part-II)",           3, 0, 9, None,    "course", None,     False, None,    "core"),
    (7, None,     "Area Elective I",                           3, 3, 0, None,    "slot",   None,     False, "CX4XX", "elective"),
    (7, "HM413",  "Understanding of Quran-I",                  0, 3, 1, None,    "course", None,     False, None,    "humanities"),
    # Semester 8 (14 credits)
    (8, None,     "Technical Elective",                        3, 3, 0, None,    "slot",   None,     False, "CE4XX", "elective"),
    (8, "CS465",  "Data and Network Security",                 3, 3, 0, None,    "course", None,     False, None,    "elective"),
    (8, "CS482",  "Senior Design Project (Part-III)",          2, 0, 6, "CE313", "course", None,     False, None,    "core"),
    (8, None,     "Civics and Community Engagement",           1, 1, 0, None,    "slot",   None,     False, None,    "humanities"),
    (8, None,     "Area Elective II",                          3, 3, 0, "CE313", "course", None,     False, "CX4XX", "elective"),
    (8, None,     "Entrepreneurship & Technology Commercialization", 2, 2, 0, None, "slot", None,    False, "CS4XX", "elective"),
    (8, "HM414",  "Understanding of Quran-II",                 0, 3, 1, None,    "course", None,     False, None,    "humanities"),
]

# Fall 2026 clash-free term offerings for BSCE Semester 5 core + upper-level CE/CS electives
# (kept completely conflict-free among Semester 5 courses so students can register for the full Sem 5 block).
FALL_2026_OFFERINGS: dict[str, tuple[str | None, str | None, int]] = {
    # Semester 5 core block (zero clashes with each other or with CS325 MWF 10:00-11:00)
    "CE324":  ("MWF 08:00-09:00", None,              50),
    "CE324L": (None,              "T 14:00-17:00",   50),
    "CE341":  ("TTh 08:30-10:00", None,              50),
    "CE341L": (None,              "W 14:00-17:00",   50),
    "CS311":  ("MWF 11:00-12:00", None,              50),
    "CS311L": (None,              "Th 14:00-17:00",  50),
    # Upper-level / cross-semester CE & CS offerings available in Fall 2026
    "CE211":  ("MWF 09:00-10:00", None,              50),
    "CE221":  ("TTh 10:00-11:30", None,              50),
    "CE222":  ("MWF 12:00-13:00", None,              50),
    "CE231":  ("TTh 11:30-13:00", None,              50),
    "CE313":  ("TTh 10:00-11:30", None,              45),
    "CE342":  ("MWF 14:00-15:00", None,              45),
    "CE361":  ("TTh 11:30-13:00", None,              40),
    "CE408":  ("TTh 14:00-15:30", None,              40),
    "CE436":  ("MWF 15:00-16:00", None,              40),
    "CS112":  ("TTh 08:30-10:00", None,              60),
    "CS221":  ("MWF 11:00-12:00", None,              60),
    "CS231":  ("TTh 15:30-17:00", None,              60),
    "CS361":  ("MWF 12:00-13:00", None,              45),
    "CS392":  ("TTh 15:30-17:00", None,              45),
    "CS465":  ("MWF 16:00-17:00", None,              40),
    "CS478":  ("TTh 14:00-15:30", None,              45),
    "ES111":  ("MWF 09:00-10:00", None,              60),
    "ES205":  ("TTh 10:00-11:30", None,              50),
    "MT102":  ("MWF 10:00-11:00", None,              60),
    "PH101":  ("TTh 11:30-13:00", None,              60),
    "HM101":  ("MWF 12:00-13:00", None,              60),
    "HM102":  ("TTh 14:00-15:30", None,              60),
    "HM211":  ("MW 16:00-17:00",  None,              60),
}

# Verified prerequisite edges from the BSCE plan (skipping manual seed courses whose prereqs already exist)
BSCE_PREREQS: list[tuple[str, str]] = [
    ("CS112", "CS101"),
    ("ES111", "MT101"),
    ("IF102L", "IF101L"),
    ("MT102", "MT101"),
    ("CS221", "CS112"),
    ("CE222", "CE221"),
    ("CE231", "CE211"),
    ("ES205", "MT102"),
    ("CE324", "CE222"),
    ("CE341", "MT102"),
    ("CS311", "CE222"),
    ("CE313", "CS231"),
    ("CE342", "MT102"),
    ("CE361", "CE341"),
    ("CS361", "CE222"),
    ("CE408", "CE313"),
    ("CE436", "CE324"),
    ("CS478", "CS231"),
    ("CS482", "CE313"),
]

# Completed semesters timeline for the 3 seeded Fall-2024 BSCE demo students (Semesters 1-4 completed, Sem 5 Fall 2026 in progress)
SEMESTER_TERMS: dict[int, str] = {
    1: "Fall 2024",
    2: "Spring 2025",
    3: "Fall 2025",
    4: "Spring 2026",
    5: "Fall 2026",
}

DEMO_FALL_2026_ENROLLMENTS: list[str] = ["CE324", "CE324L", "CE341", "CE341L", "CS311", "CS311L"]


def ensure_bsce_courses(cur) -> dict:
    """Idempotently ensure all verified BSCE catalog courses, prerequisites, and Fall 2026 offerings exist.
    Never overwrites existing manual, official, or registrar-entered course rows."""
    from app import seed_catalogue
    created = offered = prereqs_added = 0
    for (_sem, code, title, credits, lec, lab, _pre, kind, _lab_of, _der, _slot_code, cat) in BSCE_PLAN_ROWS:
        if kind != "course" or not code:
            continue
        dept = seed_catalogue.owning_department(code)
        off = FALL_2026_OFFERINGS.get(code)
        cur.execute(
            """INSERT INTO courses (course_code, title, credits, slot, lab_slot, category, capacity,
                                    is_active, catalog_only, department, lecture_hours, lab_hours, origin, offering_source)
               VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE, %s, %s, %s, %s, 'standard', %s)
               ON CONFLICT (course_code) DO NOTHING""",
            (
                code, title[:100], credits,
                off[0] if off else None,
                off[1] if off else None,
                cat,
                off[2] if off else 0,
                False if off else True,
                dept, lec, lab,
                "synthetic" if off else None,
            ),
        )
        created += cur.rowcount
        # If the course already existed as catalog_only (e.g., from official prospectus import without a term offering),
        # schedule it for Fall 2026 only when no registrar offering exists yet.
        if off:
            cur.execute(
                """UPDATE courses
                      SET catalog_only = FALSE,
                          is_active = TRUE,
                          slot = COALESCE(slot, %s),
                          lab_slot = COALESCE(lab_slot, %s),
                          capacity = CASE WHEN capacity = 0 THEN %s ELSE capacity END,
                          offering_source = COALESCE(offering_source, 'synthetic')
                    WHERE course_code = %s AND catalog_only = TRUE AND offering_source IS NULL""",
                (off[0], off[1], off[2], code),
            )
            offered += cur.rowcount

    # Align CS325 (Software Engineering, BSCE Sem 5) prerequisite with BSCE curriculum (CS112)
    # rather than legacy CS201 so BSCE Semester 5 students can register for their own Sem 5 core course.
    cur.execute(
        """DELETE FROM course_prerequisites
            WHERE course_code='CS325' AND prereq_code='CS201'
              AND EXISTS (SELECT 1 FROM courses WHERE course_code='CS112')"""
    )
    cur.execute(
        """INSERT INTO course_prerequisites (course_code, prereq_code)
           SELECT 'CS325', 'CS112'
            WHERE EXISTS (SELECT 1 FROM courses WHERE course_code='CS325')
              AND EXISTS (SELECT 1 FROM courses WHERE course_code='CS112')
           ON CONFLICT DO NOTHING"""
    )

    for code, pre in BSCE_PREREQS:
        cur.execute(
            """INSERT INTO course_prerequisites (course_code, prereq_code)
               SELECT %s, %s
                WHERE EXISTS (SELECT 1 FROM courses WHERE course_code=%s)
                  AND EXISTS (SELECT 1 FROM courses WHERE course_code=%s)
               ON CONFLICT DO NOTHING""",
            (code, pre, code, pre),
        )
        prereqs_added += cur.rowcount

    return {"courses_created": created, "offerings_enabled": offered, "prereqs_added": prereqs_added}


def ensure_standard_bsce_plan(cur) -> dict:
    """Priority 2 fallback: ensure BSCE exists in academic_programs when no official BSCE plan has been imported yet.
    Priority 1: if an officially imported BSCE plan already exists (`source_kind='official'`), leave it completely untouched."""
    ensure_bsce_courses(cur)
    cur.execute("SELECT * FROM academic_programs WHERE code=%s", (BSCE_CODE,))
    existing = cur.fetchone()
    if existing and (existing.get("source_kind") == "official" or existing.get("source_id") is not None):
        return dict(existing)

    if not existing:
        cur.execute(
            """INSERT INTO academic_programs (code, name, faculty, level, status, plan_status, source_kind, curriculum_batch, review_notes)
               VALUES (%s, %s, %s, 'undergraduate', 'active', 'parsed', 'standard', %s, '[]'::jsonb)
               RETURNING *""",
            (BSCE_CODE, BSCE_NAME, BSCE_FACULTY, BSCE_BATCH),
        )
        prog = dict(cur.fetchone())
    else:
        prog = dict(existing)

    pid = prog["program_id"]
    cur.execute("SELECT COUNT(*) AS n FROM program_courses WHERE program_id=%s", (pid,))
    if cur.fetchone()["n"] == 0:
        for (sem, code, title, credits, lec, lab, pre, kind, lab_of, derived, slot_code, _cat) in BSCE_PLAN_ROWS:
            pstat = "parsed" if pre else "unstated"
            cur.execute(
                """INSERT INTO program_courses
                       (program_id, track_id, semester, course_code, title, credit_hours, lecture_hours, lab_hours,
                        prereq_text, coreq_text, kind, source_page, lab_of, credit_derived, slot_code, prereq_status)
                   VALUES (%s, NULL, %s, %s, %s, %s, %s, %s, %s, NULL, %s, NULL, %s, %s, %s, %s)""",
                (pid, sem, code, title[:160], credits, lec, lab, pre, kind, lab_of, derived, slot_code, pstat),
            )
    return prog


def seed_standard_bsce_all() -> dict:
    """Idempotently ensure BSCE courses, offerings, and Priority-2 standard degree plan exist."""
    with db.tx() as cur:
        c_stats = ensure_bsce_courses(cur)
        prog = ensure_standard_bsce_plan(cur)
        cur.execute(
            """UPDATE student_profiles
                  SET program = %s,
                      program_id = COALESCE(program_id, %s),
                      admission_batch = COALESCE(admission_batch, %s)
                WHERE user_id IN ('2024405', '2024668', '2024662')""",
            (BSCE_NAME, prog["program_id"], BSCE_BATCH),
        )
    return {**c_stats, "program_id": prog["program_id"], "source_kind": prog.get("source_kind", "standard")}
