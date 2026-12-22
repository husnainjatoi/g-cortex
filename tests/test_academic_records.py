"""Round 2: official grading scale and CGPA, repeat attempts, provenance of records, synthetic test data, course details and timetables."""
import psycopg2
import pytest

from app import db, seed_academic
from app.services import auth, courses, curriculum
from app.services.errors import Forbidden, NotFound, ValidationFailed

STUDENT = "T900001"


@pytest.fixture
def student():
    """A dedicated test student (created once; audit rows keep referring to it, so it is reset rather than deleted)."""
    if not db.query_one("SELECT 1 AS x FROM users WHERE user_id=%s", (STUDENT,)):
        auth.create_user(None, user_id=STUDENT, full_name="Test Student", email="t900001@giki.edu.pk", role="student", password="Test-pass-123", must_change=False)
    with db.tx() as cur:
        cur.execute("""INSERT INTO student_profiles (user_id, program, current_semester) VALUES (%s,'BS Zeta Engineering',3)
                       ON CONFLICT (user_id) DO UPDATE SET program=EXCLUDED.program, current_semester=3, program_id=NULL""", (STUDENT,))
        cur.execute("DELETE FROM course_history WHERE user_id=%s", (STUDENT,))
    yield STUDENT
    with db.tx() as cur:
        cur.execute("DELETE FROM course_history WHERE user_id=%s", (STUDENT,))
        cur.execute("DELETE FROM enrollments WHERE user_id=%s", (STUDENT,))


def me(sid=STUDENT):
    from app.services.actor import Actor
    return Actor(sid, "student", frozenset(), "web", "Test")


# ── Official grading scale and CGPA ─────────────────────────

def test_cgpa_uses_the_official_scale_and_excludes_w(actors, student):
    acad = actors["acad"]
    for code, grade in (("CS101", "A"), ("CS102", "B-"), ("MT101", "F"), ("HU101", "W"), ("CS201", "D+")):
        courses.set_course_history(acad, student, code, grade, "Fall 2025")
    rec = courses.academic_record(me())
    # A 4.00*3 + B- 2.67*3 + F 0*3 + D+ 1.33*4 = 25.33 over 13 GPA credits (W not counted)
    assert rec["cgpa"] == round(25.33 / 13, 2) and rec["gpa_credits"] == 13
    assert rec["credits_earned"] == 3 + 3 + 4                     # F and W earn no credit
    assert [t["term"] for t in rec["terms"]] == ["Fall 2025"] and rec["terms"][0]["gpa"] == rec["cgpa"]
    assert rec["unofficial"] is False                            # everything came from the registrar
    assert rec["grading_scale"]["D+"] == 1.33 and "A+" not in rec["grading_scale"]


def test_invalid_grades_are_rejected_by_service_and_database(actors, student):
    with pytest.raises(ValidationFailed):
        courses.set_course_history(actors["acad"], student, "CS101", "A+")
    with pytest.raises(psycopg2.errors.CheckViolation):
        with db.tx() as cur:
            cur.execute("INSERT INTO course_history (user_id, course_code, grade, term) VALUES (%s,'CS101','A+','Fall 2025')", (student,))


def test_repeats_keep_every_attempt_and_the_latest_counts(actors, student):
    acad = actors["acad"]
    courses.set_course_history(acad, student, "CS101", "A", "Fall 2025")
    courses.set_course_history(acad, student, "CS201", "F", "Fall 2025")
    assert not courses.check_prerequisites(me(), "CS271")["eligible"]              # CS271 needs CS201: an F does not satisfy it
    r = courses.set_course_history(acad, student, "CS201", "B", "Spring 2026")
    assert r["attempt"] == 2
    assert courses.check_prerequisites(me(), "CS271")["eligible"]
    rec = courses.academic_record(me())
    cs201 = [h for h in rec["history"] if h["course_code"] == "CS201"]
    assert [(h["grade"], h["counted"], h["repeated"]) for h in cs201] == [("F", False, True), ("B", True, False)]   # both on the transcript
    assert rec["cgpa"] == round((4.0 * 3 + 3.0 * 4) / 7, 2)
    assert [t["term"] for t in rec["terms"]] == ["Fall 2025", "Spring 2026"]         # chronological, with term GPAs
    assert rec["terms"][0]["gpa"] == round((4.0 * 3 + 0.0 * 4) / 7, 2)               # the term GPA keeps the F of that term
    # a lower later grade still counts (official rule), and a correction in the same term does not create an attempt
    courses.set_course_history(acad, student, "CS201", "D", "Fall 2026")
    courses.set_course_history(acad, student, "CS201", "C", "Fall 2026")
    rows = db.query("SELECT attempt, grade, term FROM course_history WHERE user_id=%s AND course_code='CS201' ORDER BY attempt", (student,))
    assert [(r["attempt"], r["grade"]) for r in rows] == [(1, "F"), (2, "B"), (3, "C")]
    assert courses.academic_record(me())["cgpa"] == round((4.0 * 3 + 2.0 * 4) / 7, 2)


def test_withdrawal_never_replaces_an_earlier_result(actors, student):
    acad = actors["acad"]
    courses.set_course_history(acad, student, "CS201", "D+", "Fall 2025")
    courses.set_course_history(acad, student, "CS201", "W", "Spring 2026")            # started a repeat, then withdrew
    rec = courses.academic_record(me())
    counted = [h for h in rec["history"] if h["counted"]]
    assert [(h["grade"], h["term"]) for h in counted] == [("D+", "Fall 2025")] and rec["cgpa"] == 1.33
    assert courses.check_prerequisites(me(), "CS271")["eligible"]                    # D+ is a pass
    courses.set_course_history(acad, student, "CS201", None, "Spring 2026")           # removing one attempt
    assert db.query_one("SELECT COUNT(*) AS n FROM course_history WHERE user_id=%s", (student,))["n"] == 1


def test_records_are_private_and_only_the_registrar_writes(actors, student):
    with pytest.raises(Forbidden):
        courses.academic_record(actors["s1"], student)                               # another student's transcript
    with pytest.raises(Forbidden):
        courses.set_course_history(actors["s1"], student, "CS101", "A")
    with pytest.raises(Forbidden):
        courses.set_course_history(actors["mess"], student, "CS101", "A")            # wrong administrative scope
    assert courses.academic_record(actors["acad"], student)["student_id"] == student


# ── Synthetic test records ──────────────────────────────────

def test_synthetic_grade_distribution_is_realistic_and_deterministic():
    grades = [seed_academic.synthetic_grade("S1", f"XX{i:03d}") for i in range(400)]
    assert set(grades) <= set(courses.GRADES) and len(set(grades)) >= 8
    assert grades.count("A") / len(grades) < 0.4                                       # not "everything is an A"
    assert grades == [seed_academic.synthetic_grade("S1", f"XX{i:03d}") for i in range(400)]
    assert "F" not in {seed_academic.synthetic_grade("S2", f"XX{i:03d}", allow_fail=False) for i in range(400)}
    assert seed_academic.ability("2024405") != seed_academic.ability("2024668")


@pytest.mark.parametrize("current,back,expected", [("Fall 2026", 0, "Fall 2026"), ("Fall 2026", 1, "Spring 2026"), ("Fall 2026", 4, "Fall 2024"),
                                                     ("Spring 2026", 1, "Fall 2025")])
def test_term_labels(current, back, expected):
    assert seed_academic.term_for(current, back) == expected


@pytest.fixture
def zeta(actors):
    """A small official-looking programme made only of test (ZZ) courses."""
    with db.tx() as cur:
        rows = [("ZZ101", "Programming Basics", 3, 3, 0), ("ZZ102", "Calculus Basics", 3, 3, 0), ("ZZ103", "Summer Training (Pass/Fail)", 1, 0, 0),
                ("ZZ201", "Data Structures", 3, 3, 0), ("ZZ201L", "Data Structures Lab", 1, 0, 3), ("ZZ202", "Digital Logic", 3, 3, 0),
                ("ZZ203", "Communication Skills", 2, 2, 0), ("ZZ204", "Discrete Mathematics", 3, 3, 0), ("ZZ299", "Design Project", 3, 0, 9)]
        for code, title, cr, lec, lab in rows:
            cur.execute("""INSERT INTO courses (course_code, department, title, credits, catalog_only, origin, capacity, lecture_hours, lab_hours, description)
                           VALUES (%s,'Faculty of Computer Science and Engineering',%s,%s,TRUE,'official',0,%s,%s,'An unverified description from an older catalogue.')""", (code, title, cr, lec, lab))
        cur.execute("INSERT INTO course_prerequisites (course_code, prereq_code) VALUES ('ZZ201','ZZ101')")
        cur.execute("INSERT INTO academic_programs (code, name, plan_status) VALUES ('ZZE','BS Zeta Engineering','parsed') RETURNING program_id")
        pid = cur.fetchone()["program_id"]
        for sem, code, cr, lec, lab in ((1, "ZZ101", 3, 3, 0), (1, "ZZ102", 3, 3, 0), (2, "ZZ103", 1, 0, 0), (3, "ZZ201", 3, 3, 0), (3, "ZZ201L", 1, 0, 3),
                                        (3, "ZZ202", 3, 3, 0), (3, "ZZ203", 2, 2, 0), (3, "ZZ204", 3, 3, 0), (3, "ZZ299", 3, 0, 9)):
            cur.execute("""INSERT INTO program_courses (program_id, semester, course_code, title, credit_hours, lecture_hours, lab_hours, prereq_text, source_page)
                           SELECT %s,%s,course_code,title,%s,%s,%s,%s,10 FROM courses WHERE course_code=%s""",
                        (pid, sem, cr, lec, lab, "ZZ101" if code == "ZZ201" else None, code))
        cur.execute("UPDATE student_profiles SET program_id=%s WHERE user_id=%s", (pid, STUDENT))
    yield pid
    with db.tx() as cur:
        cur.execute("UPDATE student_profiles SET program_id=NULL WHERE program_id=%s", (pid,))
        cur.execute("DELETE FROM enrollments WHERE course_code LIKE 'ZZ%%'")
        cur.execute("DELETE FROM course_history WHERE course_code LIKE 'ZZ%%'")
        cur.execute("DELETE FROM academic_programs WHERE program_id=%s", (pid,))


def test_synthetic_grades_replace_only_synthetic_markers(actors, student, zeta):
    with db.tx() as cur:
        for code in ("ZZ101", "ZZ102", "ZZ103"):     # what the old demo initialiser wrote
            cur.execute("INSERT INTO course_history (user_id, course_code, grade, term, source) VALUES (%s,%s,'P','Demo assumption','synthetic')", (student, code))
        cur.execute("INSERT INTO course_history (user_id, course_code, grade, term, source) VALUES (%s,'CS101','B+','Previous','seed')", (student,))
        cur.execute("INSERT INTO course_history (user_id, course_code, grade, term) VALUES (%s,'MT101','A-','Fall 2025')", (student,))   # registrar
    with pytest.raises(Forbidden):
        seed_academic.assign_synthetic_grades(actors["s1"], [student])
    r = seed_academic.assign_synthetic_grades(actors["acad"], [student])
    assert r["students"][0]["letter_grades_assigned"] == 2
    hist = {h["course_code"]: h for h in db.query("SELECT * FROM course_history WHERE user_id=%s", (student,))}
    assert hist["ZZ101"]["grade"] in courses.GRADE_POINTS and hist["ZZ101"]["grade"] not in ("F",)   # ZZ101 is a prerequisite: never failed/withdrawn
    assert hist["ZZ101"]["source"] == "synthetic" and hist["ZZ101"]["term"] == "Fall 2025"           # semester 1 of a student now in semester 3
    assert hist["ZZ103"]["grade"] == "P"                                                               # official pass/fail course keeps P
    assert hist["CS101"]["grade"] == "B+" and hist["CS101"]["source"] == "seed" and hist["CS101"]["term"] != "Previous"
    assert hist["MT101"]["grade"] == "A-" and hist["MT101"]["term"] == "Fall 2025" and hist["MT101"]["source"] == "registrar"
    before = db.query("SELECT course_code, grade, term FROM course_history WHERE user_id=%s ORDER BY 1", (student,))
    assert seed_academic.assign_synthetic_grades(actors["acad"], [student])["students"][0]["letter_grades_assigned"] == 0
    assert db.query("SELECT course_code, grade, term FROM course_history WHERE user_id=%s ORDER BY 1", (student,)) == before   # idempotent
    assert courses.academic_record(me())["unofficial"] is True


# ── Timetables: representation, distribution, registration ──

def test_slot_formats():
    assert courses.parse_slot("MWF 09:00-10:00") == [("M", 540, 600), ("W", 540, 600), ("F", 540, 600)]
    assert courses.parse_slot("M 09:00-10:30; Th 11:00-12:30") == [("M", 540, 630), ("Th", 660, 750)]
    for bad in ("M 09:00-10:30; M 10:00-11:00", "MWF 9-10", "X 09:00-10:00", "M 10:00-09:00"):
        with pytest.raises(ValidationFailed):
            courses.parse_slot(bad)
    a = {"course_code": "A1", "slot": "M 09:00-10:30; Th 11:00-12:30", "lab_slot": None}
    b = {"course_code": "B1", "slot": "TTh 12:00-13:00", "lab_slot": None}
    assert [c["day"] for c in courses.find_conflicts(a, b)] == ["Th"]


def test_week_planner_spreads_a_cohort_without_clashes():
    block = [{"course_code": c, "title": t, "credit_hours": cr, "lecture_hours": lec, "lab_hours": lab} for c, t, cr, lec, lab in
             (("Q301", "A", 3, 3, 0), ("Q301L", "A lab", 1, 0, 3), ("Q302", "B", 3, 3, 0), ("Q302L", "B lab", 1, 0, 3), ("Q303", "C", 3, 3, 0),
              ("Q304", "D", 2, 2, 0), ("Q305", "E", 3, 3, 0), ("Q306", "F", 1, 1, 0), ("Q399", "Senior Project", 3, 0, 9))]
    fixed = [("M", 8 * 60, 9 * 60)]
    placed = seed_academic.plan_week(block, fixed)
    assert "Q399" not in placed and len(placed) == 8                     # projects have no weekly slot
    meetings = [m for p in placed.values() for m in p["meetings"]] + fixed
    assert not any(seed_academic._overlaps([a], [b]) for i, a in enumerate(meetings) for b in meetings[i + 1:])
    for lab in ("Q301L", "Q302L"):                                         # a lab never falls on its own lecture's day
        assert not {d for d, _, _ in placed[lab]["meetings"]} & {d for d, _, _ in placed[lab[:-1]]["meetings"]}
    load = {}
    for d, s, e in meetings:
        load[d] = load.get(d, 0) + (e - s)
    assert set(load) == {"M", "T", "W", "Th", "F"} and max(load.values()) <= 7 * 60   # spread over the whole week
    assert all(not (s < 14 * 60 and 13 * 60 < e) for d, s, e in meetings if (d, s, e) not in fixed)   # lunch hour kept free


def test_synthetic_offerings_are_clash_free_registrable_and_reversible(actors, student, zeta):
    with db.tx() as cur:   # an offering entered by the academic office is kept as it is
        cur.execute("""UPDATE courses SET catalog_only=FALSE, slot='MWF 08:00-09:00', capacity=40, offering_source='registrar', instructor='Dr. Office', instructor_verified=TRUE
                       WHERE course_code='ZZ204'""")
    with pytest.raises(Forbidden):
        seed_academic.schedule_synthetic_offerings(actors["s1"], "ZZE", [3])
    with pytest.raises(NotFound):
        seed_academic.schedule_synthetic_offerings(actors["acad"], "NOPE", [3])
    out = seed_academic.schedule_synthetic_offerings(actors["acad"], "ZZE", [3])
    sched = {c["course_code"]: c for c in out["semesters"][3]}
    assert set(sched) == {"ZZ201", "ZZ201L", "ZZ202", "ZZ203", "ZZ299"} and sched["ZZ299"]["slot"] is None
    rows = {r["course_code"]: r for r in db.query("SELECT * FROM courses WHERE course_code LIKE 'ZZ2%%'")}
    assert rows["ZZ204"]["slot"] == "MWF 08:00-09:00" and rows["ZZ204"]["offering_source"] == "registrar"
    assert rows["ZZ201"]["offering_source"] == "synthetic" and not rows["ZZ201"]["catalog_only"]
    assert rows["ZZ201"]["instructor"] and rows["ZZ201"]["staffing_source"] == "synthetic" and not rows["ZZ201"]["instructor_verified"]   # fictional, marked
    assert rows["ZZ201L"]["slot"] is None and rows["ZZ201L"]["lab_slot"] and rows["ZZ201L"]["lab_room"]
    again = seed_academic.schedule_synthetic_offerings(actors["acad"], "ZZE", [3])                     # idempotent
    assert not any(c["scheduled"] for c in again["semesters"].get(3, []))
    # a student of that semester can register for the whole block without a single clash
    courses.set_course_history(actors["acad"], student, "ZZ101", "B", "Fall 2025")
    for code in ("ZZ201", "ZZ201L", "ZZ202", "ZZ203", "ZZ204", "ZZ299"):
        assert courses.register(me(), code)["ok"], code
    t = courses.timetable(me())
    assert t["has_conflicts"] is False and len(t["courses"]) == 6
    assert any(e["room"] for e in t["entries"] if e["course_code"] == "ZZ201L")
    # withdrawing the generated offerings never strands registered students
    cleared = seed_academic.schedule_synthetic_offerings(actors["acad"], "ZZE", [3], clear=True)["cleared"]
    assert cleared == []
    for code in ("ZZ201", "ZZ201L", "ZZ202", "ZZ203", "ZZ299"):
        courses.drop(me(), code)
    cleared = seed_academic.schedule_synthetic_offerings(actors["acad"], "ZZE", [3], clear=True)["cleared"]
    assert sorted(cleared) == ["ZZ201", "ZZ201L", "ZZ202", "ZZ203", "ZZ299"]
    assert db.query_one("SELECT catalog_only, offering_source FROM courses WHERE course_code='ZZ204'") == {"catalog_only": False, "offering_source": "registrar"}


# ── Course details ──────────────────────────────────────────

def test_course_details_separate_catalogue_offering_and_record(actors, student, zeta):
    seed_academic.schedule_synthetic_offerings(actors["acad"], "ZZE", [3])
    courses.set_course_history(actors["acad"], student, "ZZ201", "F", "Fall 2025")
    courses.set_course_history(actors["acad"], student, "ZZ201", "B+", "Spring 2026")
    d = courses.get_course(me(), "ZZ201")
    assert d["programmes"] == [{"code": "ZZE", "name": "BS Zeta Engineering", "semester": 3, "prereq_text": "ZZ101", "track": None}]
    assert d["description_source"] == "generated" and "older catalogue" not in d["description"] and "Data Structures" in d["description"]   # unverifiable text replaced by a default
    o = d["offering"]
    assert o["offered"] and o["provisional"] and o["instructor"] and o["instructor_confirmed"] is False and o["room"].startswith("FCSE")
    assert {m["kind"] for m in o["meetings"]} == {"lecture", "lab"} and o["lab_course"]["course_code"] == "ZZ201L"   # the separate lab course belongs to the details
    assert o["lab_room"] == o["lab_course"]["lab_room"] and o["lab_course"]["instructor"] == o["instructor"]
    assert [(r["grade"], r["counted"]) for r in d["my_record"]] == [("F", False), ("B+", True)]
    assert d["prerequisite_chain"][0]["course_code"] == "ZZ101"
    catalogue_only = courses.get_course(me(), "ZZ102")
    assert catalogue_only["offering"]["offered"] is False and catalogue_only["offering"]["meetings"] == []
    seeded = courses.get_course(me(), "CS232")              # a team-made offering: shown, but provisional and not a confirmed assignment
    assert seeded["offering"]["provisional"] is True and seeded["offering"]["instructor_confirmed"] is False and seeded["description"]


def test_admin_edits_become_the_institutions_data(actors, zeta):
    seed_academic.schedule_synthetic_offerings(actors["acad"], "ZZE", [3])
    courses.update_course(actors["acad"], "ZZ202", slot="M 09:00-10:30; Th 11:00-12:30", room="Room 7", instructor="Dr. Assigned")
    row = db.query_one("SELECT offering_source, instructor_verified, room FROM courses WHERE course_code='ZZ202'")
    assert row == {"offering_source": "registrar", "instructor_verified": True, "room": "Room 7"}
    d = courses.get_course(actors["acad"], "ZZ202")["offering"]
    assert d["provisional"] is False and d["instructor_confirmed"] is True
    assert [(m["day"], m["start"]) for m in d["meetings"]] == [("M", "09:00"), ("Th", "11:00")]
    with pytest.raises(ValidationFailed):
        courses.update_course(actors["acad"], "ZZ202", slot="M 09:00-10:30; M 10:00-11:00")


def test_migration_013_schema():
    pk = db.query_one("""SELECT pg_get_constraintdef(oid) AS d FROM pg_constraint WHERE conrelid='course_history'::regclass AND contype='p'""")["d"]
    assert pk == "PRIMARY KEY (user_id, course_code, attempt)"
    cols = {r["column_name"]: r["column_default"] for r in db.query("SELECT column_name, column_default FROM information_schema.columns WHERE table_name='course_history'")}
    assert "'registrar'" in cols["source"]
    seeded = db.query("SELECT DISTINCT source, term FROM course_history WHERE user_id='2024405'")
    assert {r["source"] for r in seeded} <= {"seed", "synthetic"} and seeded and all(r["term"] != "Previous" for r in seeded)
