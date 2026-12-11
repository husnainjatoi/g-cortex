"""Complete course details (owner decision 2026-12-10): description, instructor, lecture room and lab for every course; official data first,
generated data marked; descriptions editable by authorised administrators only, with an audit trail."""
import pytest
from fastapi.testclient import TestClient

from app import db, seed_academic, seed_catalogue
from app.services import courses
from app.services.errors import Forbidden, ValidationFailed
from tests.conftest import PASSWORD

DOC = "https://giki.edu.pk/wp-content/uploads/catalogue-test/prospectus.pdf"
OLD = "https://giki.edu.pk/wp-content/uploads/catalogue-test/prospectus-old.pdf"
FCSE = "Faculty of Computer Science and Engineering"


@pytest.fixture
def catalogue(actors):
    """Test courses (ZZ codes) and two official-looking documents: a current one and an older edition that re-used a code for another course."""
    with db.tx() as cur:
        cur.execute("""INSERT INTO knowledge_sources (url, title, doc_type, status, series, version_label, full_text) VALUES
                       (%s,'Prospectus (test)','pdf','active','zz_test','2025',%s), (%s,'Prospectus old (test)','pdf','superseded','zz_test','2019',%s)""",
                    (DOC, "<<PAGE 5>> CORE COURSES ZZ301 Systems Programming (3 0 3): Processes, threads and system calls in C, with weekly programming "
                          "assignments on a Unix system. Prerequisite(s): ZZ101 Core for: CS ZZ303 Data Mining (2 3 3): Association rules, clustering and "
                          "classification of large data sets. Prerequisite(s): None",
                     OLD, "<<PAGE 9>> ZZ302 Fluid Dynamics (3 0 3): Flow of liquids in pipes and open channels, measured in the fluids laboratory. "
                          "Prerequisite(s): None ZZ303 Data Mining (2 3 3): An older text about mining that the current edition replaced. Prerequisite(s): None"))
        rows = [("ZZ101", "Programming Basics", 3, 3, 0, False, "MWF 08:00-09:00"), ("ZZ301", "Systems Programming", 3, 3, 0, False, "TTh 08:00-09:30"),
                ("ZZ301L", "Systems Programming Lab", 1, 0, 3, True, None), ("ZZ302", "Machine Learning Foundations", 3, 3, 0, True, None),
                ("ZZ303", "Data Mining", 3, 2, 3, True, None), ("ZZ399", "Senior Design Project", 3, 0, 9, True, None)]
        for code, title, cr, lec, lab, cat, slot in rows:
            cur.execute("""INSERT INTO courses (course_code, department, title, credits, catalog_only, origin, capacity, lecture_hours, lab_hours, slot)
                           VALUES (%s,%s,%s,%s,%s,'official',%s,%s,%s,%s)""", (code, FCSE, title, cr, cat, 0 if cat else 40, lec, lab, slot))
        cur.execute("INSERT INTO course_prerequisites (course_code, prereq_code) VALUES ('ZZ301','ZZ101')")
    yield
    with db.tx() as cur:
        cur.execute("DELETE FROM knowledge_sources WHERE url IN (%s,%s)", (DOC, OLD))


def zz(code):
    return db.query_one("SELECT * FROM courses WHERE course_code=%s", (code,))


def test_every_course_gets_description_instructor_and_rooms(actors, catalogue):
    r = seed_catalogue.complete_catalogue(actors["acad"])
    assert r["ok"]
    gaps = db.query("""SELECT course_code FROM courses WHERE description IS NULL OR description='' OR instructor IS NULL
                       OR (room IS NULL AND lab_room IS NULL)""")
    assert gaps == []
    assert seed_catalogue.complete_catalogue(actors["acad"]) == {"ok": True, "descriptions_official": 0, "descriptions_generated": 0, "staffed": 0}   # idempotent


def test_official_descriptions_first_and_never_from_a_reused_code(actors, catalogue):
    seed_catalogue.complete_catalogue(actors["acad"])
    a, b, c = zz("ZZ301"), zz("ZZ302"), zz("ZZ303")
    assert a["description_source"] == "official" and a["description"].startswith("Processes, threads and system calls")
    assert "Prerequisite" not in a["description"]
    # the old edition printed ZZ302 as "Fluid Dynamics": that text must not describe "Machine Learning Foundations"
    assert b["description_source"] == "generated" and "Fluid" not in b["description"] and "Machine Learning Foundations" in b["description"]
    assert c["description_source"] == "official" and c["description"].startswith("Association rules")   # the current edition wins over the older one


def test_generated_descriptions_use_the_courses_own_data(actors, catalogue):
    seed_catalogue.complete_catalogue(actors["acad"])
    lab, project, ml = zz("ZZ301L")["description"], zz("ZZ399")["description"], zz("ZZ302")["description"]
    assert "laboratory component of ZZ301 Systems Programming" in lab and FCSE in lab
    assert "supervised" in project and "project" in project
    assert ml.startswith("Machine Learning Foundations covers supervised and unsupervised learning")   # subject topics lead
    assert f"offered by the {FCSE} as a 3-credit-hour computing course" in ml
    sp = seed_catalogue.default_description({"course_code": "CS377", "title": "Quantum Origami", "credits": 3}, [], [])   # no topic entry
    assert sp.startswith("Quantum Origami is a 3-credit-hour") and "builds an in-depth understanding of quantum origami" in sp   # level 3
    assert seed_catalogue.course_topics("Machine Learning Foundations") != seed_catalogue.course_topics("Geotechnical and Foundation Engineering")


def test_instructors_and_rooms_are_consistent_and_never_double_booked(actors, catalogue):
    with db.tx() as cur:   # a clash candidate: same time as ZZ101 for an existing synthetic instructor
        cur.execute("UPDATE courses SET catalog_only=FALSE, capacity=40, slot='MWF 08:00-09:00' WHERE course_code='ZZ302'")
    seed_catalogue.complete_catalogue(actors["acad"])
    a, b = zz("ZZ101"), zz("ZZ302")
    assert a["instructor"] != b["instructor"] and a["room"] != b["room"]      # same hour: different people, different rooms
    assert a["room"].startswith("FCSE LH-") and a["staffing_source"] == "synthetic" and a["instructor_verified"] is False
    lec, lab = zz("ZZ301"), zz("ZZ301L")
    assert lab["instructor"] == lec["instructor"]                            # the lab is supervised by the course instructor
    assert lab["lab_room"] in seed_catalogue.DEPARTMENTS["FCSE"]["labs"] and lab["room"] is None
    assert lec["lab_room"] == lab["lab_room"]                                # the lecture course shows where its lab meets
    assert zz("ZZ303")["lab_room"] == "Data Analytics Laboratory"            # subject-matched official FCSE laboratory
    assert zz("ZZ399")["lab_room"] in seed_catalogue.DEPARTMENTS["FCSE"]["labs"] and zz("ZZ399")["room"] is None


def test_names_of_real_people_in_official_documents_are_never_used():
    pools = seed_catalogue.instructor_pools(official_text="")
    victim = pools["FCSE"][0].split(" ", 1)[1]                               # e.g. "Ayesha Malik"
    again = seed_catalogue.instructor_pools(official_text=f"faculty: {victim.lower()}, phd")
    assert all(victim not in n for names in again.values() for n in names)
    every = [n for names in pools.values() for n in names]
    assert len(every) == len(set(every)) and all(n.split(" ")[0] in ("Dr.", "Mr.", "Ms.") for n in every)


def test_registrar_values_and_admin_descriptions_are_never_overwritten(actors, catalogue):
    courses.update_course(actors["acad"], "ZZ302", instructor="Dr. Real Assignment", room="Room 9", description="Written by the academic office.")
    seed_catalogue.complete_catalogue(actors["acad"])
    row = zz("ZZ302")
    assert (row["instructor"], row["room"], row["staffing_source"], row["instructor_verified"]) == ("Dr. Real Assignment", "Room 9", "registrar", True)
    assert (row["description"], row["description_source"]) == ("Written by the academic office.", "admin")
    d = courses.get_course(actors["acad"], "ZZ302")["offering"]
    assert d["instructor_confirmed"] is True


def test_only_authorised_administrators_change_descriptions(actors, catalogue):
    for who in ("s1", "fac", "mess", "req"):
        with pytest.raises(Forbidden):
            courses.update_course(actors[who], "ZZ301", description="Hacked")
    with pytest.raises(ValidationFailed):
        courses.update_course(actors["acad"], "ZZ301", description="   ")
    courses.update_course(actors["acad"], "ZZ301", description="A better description.")
    entry = db.query_one("""SELECT actor_id, detail FROM audit_log WHERE action='course.description_change' AND entity_id='ZZ301' ORDER BY 1 DESC LIMIT 1""")
    assert entry["actor_id"] == "ADMACAD" and entry["detail"]["new"] == "A better description." and "previous" in entry["detail"]
    assert zz("ZZ301")["description_source"] == "admin"


def test_description_editing_is_refused_over_http_for_students_and_faculty(actors, catalogue):
    import main
    for email, expected in (("u2024405@giki.edu.pk", 403), ("farah.saeed@giki.edu.pk", 403), ("registrar@giki.edu.pk", 200)):
        c = TestClient(main.app, base_url="http://testserver")
        assert c.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200, email
        r = c.put("/api/admin/courses/ZZ302", json={"description": "Changed over HTTP"})
        assert r.status_code == expected, (email, r.text)
        assert c.get("/api/courses/ZZ302").json()["description"]                # everyone can read it


def test_descriptions_are_never_blank_and_new_courses_are_complete(actors, catalogue):
    with db.tx() as cur:
        cur.execute("UPDATE courses SET description=NULL WHERE course_code='ZZ302'")
    row = next(r for r in courses.list_courses(actors["s1"], q="ZZ302", offered_only=False) if r["course_code"] == "ZZ302")
    assert row["description"].startswith("Machine Learning Foundations")    # shown even before one is stored
    assert courses.get_course(actors["s1"], "ZZ302")["description"]
    created = courses.create_course(actors["acad"], "ZZ305", "Cloud Computing", 3, category="elective", department=FCSE)
    assert created["description_source"] == "generated" and created["offering"]["instructor"] and created["offering"]["room"]


def test_owning_department_comes_from_the_code():
    assert seed_catalogue.owning_department("CS101", "Faculty of Materials and Chemical Engineering") == FCSE
    assert seed_catalogue.owning_department("EE213") == "Faculty of Electrical Engineering"
    assert seed_catalogue.owning_department("MT101") == "Faculty of Basic Sciences"
    assert seed_catalogue.owning_department("ZZ999", "Faculty of Computer Science & Engineering") == FCSE


def test_generated_offerings_get_department_rooms_and_instructors(actors, catalogue):
    with db.tx() as cur:
        cur.execute("INSERT INTO academic_programs (code, name, plan_status) VALUES ('ZZQ','BS Test','parsed') RETURNING program_id")
        pid = cur.fetchone()["program_id"]
        for code in ("ZZ302", "ZZ303", "ZZ301L"):
            cur.execute("""INSERT INTO program_courses (program_id, semester, course_code, title, credit_hours, lecture_hours, lab_hours)
                           SELECT %s,5,course_code,title,credits,lecture_hours,lab_hours FROM courses WHERE course_code=%s""", (pid, code))
    try:
        out = seed_academic.schedule_synthetic_offerings(actors["acad"], "ZZQ", [5])
        assert all(r["room"] and not r["room"].startswith(("Lecture Room", "Computing Lab")) for r in out["semesters"][5])
        assert all(zz(c)["instructor"] for c in ("ZZ302", "ZZ303", "ZZ301L"))
    finally:
        with db.tx() as cur:
            cur.execute("DELETE FROM academic_programs WHERE program_id=%s", (pid,))
