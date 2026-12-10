"""Round 2 screens in headless Chrome (desktop + mobile): course details, timetable with rooms, academic record by term."""
import json
import os
import subprocess

import pytest

from app import db, seed_academic
from app.services import courses
from app.services.actor import Actor
from tests.conftest import PASSWORD
from tests.test_frontend_features import server  # noqa: F401  (same real uvicorn server against the test DB)
from tests.test_frontend import CHROME, PUPPETEER, ROOT, pytestmark  # noqa: F401

S1 = Actor("2024405", "student", frozenset(), "web", "Husnain")


@pytest.fixture
def block(actors):
    """A test programme (ZZ courses) whose semester 3 is offered with generated timetables; 2024405 has a repeated course and registrations."""
    with db.tx() as cur:
        for code, title, cr, lec, lab in (("ZZ101", "Programming Basics", 3, 3, 0), ("ZZ201", "Data Structures", 3, 3, 0), ("ZZ201L", "Data Structures Lab", 1, 0, 3),
                                          ("ZZ202", "Digital Logic", 3, 3, 0), ("ZZ203", "Communication Skills", 2, 2, 0), ("ZZ204", "Discrete Mathematics", 3, 3, 0)):
            cur.execute("""INSERT INTO courses (course_code, department, title, credits, catalog_only, origin, capacity, lecture_hours, lab_hours)
                           VALUES (%s,'Faculty of Computer Science and Engineering',%s,%s,TRUE,'official',0,%s,%s)""", (code, title, cr, lec, lab))
        cur.execute("INSERT INTO course_prerequisites (course_code, prereq_code) VALUES ('ZZ201','ZZ101')")
        cur.execute("INSERT INTO academic_programs (code, name, plan_status) VALUES ('ZZE','BS Zeta Engineering','parsed') RETURNING program_id")
        pid = cur.fetchone()["program_id"]
        for sem, code in ((1, "ZZ101"), (3, "ZZ201"), (3, "ZZ201L"), (3, "ZZ202"), (3, "ZZ203"), (3, "ZZ204")):
            cur.execute("""INSERT INTO program_courses (program_id, semester, course_code, title, credit_hours, lecture_hours, lab_hours, source_page)
                           SELECT %s,%s,course_code,title,credits,lecture_hours,lab_hours,10 FROM courses WHERE course_code=%s""", (pid, sem, code))
    seed_academic.schedule_synthetic_offerings(actors["acad"], "ZZE", [3])
    courses.set_course_history(actors["acad"], "2024405", "ZZ101", "B", "Fall 2025")
    courses.set_course_history(actors["acad"], "2024405", "ZZ201", "F", "Fall 2025")
    courses.set_course_history(actors["acad"], "2024405", "ZZ201", "B+", "Spring 2026")
    for code in ("ZZ202", "ZZ201L", "ZZ203", "ZZ204"):
        courses.register(S1, code)
    for code in ("CS271", "CS325"):                       # existing seeded offerings mixed in
        try:
            courses.register(S1, code)
        except Exception:
            pass
    yield
    with db.tx() as cur:
        cur.execute("DELETE FROM enrollments WHERE user_id='2024405'")
        cur.execute("DELETE FROM course_history WHERE course_code LIKE 'ZZ%%'")
        cur.execute("DELETE FROM academic_programs WHERE program_id=%s", (pid,))


@pytest.mark.parametrize("mode", ["desktop", "mobile"])
def test_course_details_timetable_and_record(server, mode, block):  # noqa: F811
    shots = os.environ.get("UI_SHOTS")
    r = subprocess.run(["node", str(ROOT / "tests/frontend/academic_check.mjs"), server, "u2024405@giki.edu.pk", PASSWORD, mode, *([shots] if shots else [])],
                       capture_output=True, text=True, timeout=180, env={**os.environ, "PUPPETEER": PUPPETEER, "CHROME": CHROME})
    assert r.returncode == 0, r.stderr[-1500:]
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["errors"] == [], o["errors"]
    bad = {k: v for k, v in o["checks"].items() if v is not True}
    assert not bad, bad
    assert o["overflow"] is False
