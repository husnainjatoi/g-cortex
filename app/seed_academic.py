"""Synthetic academic test data: letter grades for test students and conflict-free term offerings.

Nothing here is official GIKI data. Every row written is marked (`course_history.source='synthetic'`, `courses.offering_source='synthetic'`)
so the portal can label it as unofficial and administrators can remove it. Generation is deterministic (seeded by student/course) and
idempotent; rows recorded by the institution (`source='registrar'`, offerings entered by the academic office) are never touched.

  python -m app.cli synthetic-grades 2024405 2024668 2024662
  python -m app.cli synthetic-offerings BSCS --semesters 3 5 7        [--clear]
  python -m app.cli complete-catalogue        (descriptions, instructors and rooms for every course: app.seed_catalogue)
"""
import hashlib
import random
import re

from app import db
from app.services import audit, settings
from app.services.actor import Actor
from app.services.courses import GRADE_POINTS, parse_slot
from app.services.errors import NotFound, ValidationFailed

# A realistic undergraduate spread (most results in the B range, few D/F/W) rather than straight A's.
_BASE = [("A", 10), ("A-", 14), ("B+", 18), ("B", 18), ("B-", 13), ("C+", 10), ("C", 7), ("C-", 4), ("D+", 2), ("D", 2), ("F", 1), ("W", 1)]
PASS_FAIL = re.compile(r"\b(internship|summer training|industrial training|pass\s*/\s*fail)\b", re.I)
_SEASONS = ["Spring", "Fall"]


def _rng(*parts) -> random.Random:
    return random.Random(int(hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()[:16], 16))


def ability(student_id: str) -> float:
    """A stable per-student factor (0.75 … 1.3) so different test students end up with different CGPAs."""
    return 0.75 + _rng("ability", student_id).random() * 0.55


def synthetic_grade(student_id: str, course_code: str, allow_fail: bool = True) -> str:
    a = ability(student_id)
    grades, weights = [], []
    for i, (g, w) in enumerate(_BASE):
        if not allow_fail and g in ("F", "W"):
            continue
        grades.append(g)
        weights.append(w * (a ** (6 - i)))          # stronger students shift weight towards the top of the scale
    return _rng("grade", student_id, course_code).choices(grades, weights)[0]


def term_for(current_term: str, steps_back: int) -> str:
    """term_for('Fall 2026', 1) -> 'Spring 2026'; regular semesters only (summer sessions are optional)."""
    m = re.match(r"^\s*(Spring|Fall)\s+(\d{4})\s*$", current_term or "", re.I)
    if not m:
        raise ValidationFailed(f"Current term '{current_term}' is not in the form 'Fall 2026'.")
    idx = int(m.group(2)) * 2 + (1 if m.group(1).lower() == "fall" else 0) - steps_back
    return f"{_SEASONS[idx % 2]} {idx // 2}"


def _dependents(cur, program_id: int | None) -> set[str]:
    """Courses that something else requires: an F or W there would contradict later passed courses, so they always get a passing grade."""
    cur.execute("SELECT DISTINCT prereq_code FROM course_prerequisites")
    deps = {r["prereq_code"] for r in cur.fetchall()}
    if program_id:
        cur.execute("SELECT prereq_text FROM program_courses WHERE program_id=%s AND prereq_text IS NOT NULL", (program_id,))
        for r in cur.fetchall():
            deps |= set(re.findall(r"[A-Z]{2,4}\d{3}L?", r["prereq_text"]))
    return deps


def assign_synthetic_grades(actor: Actor, student_ids: list[str]) -> dict:
    """Give the synthetic/seed records of the named test students realistic letter grades and real-looking terms.

    Only rows with source 'synthetic' (pass markers 'P' / 'Demo assumption') or 'seed' (term 'Previous') are changed; official pass/fail
    courses keep 'P'. Registrar rows are never read for change. Running it again changes nothing."""
    actor.require_scope("academic")
    if not student_ids:
        raise ValidationFailed("Name the test student accounts to update.")
    report = []
    with db.tx() as cur:
        current = settings.get(cur, "current_term")
        for sid in student_ids:
            cur.execute("SELECT sp.program_id, sp.current_semester, u.role FROM users u LEFT JOIN student_profiles sp USING (user_id) WHERE u.user_id=%s", (sid,))
            prof = cur.fetchone()
            if not prof or prof["role"] != "student":
                raise ValidationFailed(f"{sid} is not a student account.")
            sem_now = prof["current_semester"] or 1
            plan = {}
            if prof["program_id"]:
                cur.execute("SELECT course_code, MIN(semester) AS semester, MIN(title) AS title FROM program_courses WHERE program_id=%s AND course_code IS NOT NULL GROUP BY 1",
                            (prof["program_id"],))
                plan = {r["course_code"]: dict(r) for r in cur.fetchall()}
            deps = _dependents(cur, prof["program_id"])
            cur.execute("""SELECT h.course_code, h.grade, h.term, h.attempt, h.source, c.title FROM course_history h JOIN courses c USING (course_code)
                           WHERE h.user_id=%s AND ((h.source='synthetic' AND h.term='Demo assumption') OR (h.source='seed' AND h.term='Previous'))
                           FOR UPDATE OF h""", (sid,))
            graded = retermed = 0
            for r in cur.fetchall():
                code = r["course_code"]
                level = int(re.search(r"\d", code).group(0)) if re.search(r"\d", code) else 1
                sem = (plan.get(code) or {}).get("semester") or (2 * level - 1)
                sem = max(1, min(sem, sem_now - 1)) if sem_now > 1 else 1
                term = term_for(current, sem_now - sem)
                grade = r["grade"]
                if r["source"] == "synthetic" and grade == "P" and not PASS_FAIL.search(r["title"] or (plan.get(code) or {}).get("title") or ""):
                    grade = synthetic_grade(sid, code, allow_fail=code not in deps)
                    graded += 1
                cur.execute("UPDATE course_history SET grade=%s, term=%s WHERE user_id=%s AND course_code=%s AND attempt=%s",
                            (grade, term, sid, code, r["attempt"]))
                retermed += 1
            report.append({"student_id": sid, "letter_grades_assigned": graded, "terms_set": retermed})
        audit.log(cur, actor, "academic.synthetic_grades", "user", ",".join(student_ids), detail={"report": report})
    return {"ok": True, "students": report}


def seed_bsce_demo_records(student_ids: list[str] | None = None, *, include_enrollments: bool = True) -> dict:
    """Populate clean, deterministic illustrative/demo BSCE academic records for the 3 seeded students:
    - Semesters 1-4 (Fall 2024, Spring 2025, Fall 2025, Spring 2026): Completed with realistic passing grades (`source='synthetic'`).
    - Semester 5 (Fall 2026): In Progress registrations in `enrollments` (NO final grades or completed GPA).

    Idempotent: never modifies or deletes `source='registrar'` rows and never creates duplicate rows.
    """
    from app import standard_curriculum

    targets = student_ids or ["2024405", "2024668", "2024662"]
    sem1_to_4 = [(sem, code) for (sem, code, *_rest) in standard_curriculum.BSCE_PLAN_ROWS if 1 <= sem <= 4 and code]
    valid_codes = {code for _, code in sem1_to_4}
    report = []

    with db.tx() as cur:
        standard_curriculum.ensure_standard_bsce_plan(cur)
        cur.execute("SELECT program_id FROM academic_programs WHERE code=%s LIMIT 1", (standard_curriculum.BSCE_CODE,))
        prog = cur.fetchone()
        prog_id = prog["program_id"] if prog else None
        term_now = settings.get(cur, "current_term") or "Fall 2026"

        for sid in targets:
            cur.execute("SELECT 1 FROM users WHERE user_id=%s AND role='student'", (sid,))
            if not cur.fetchone():
                continue

            # Keep profile aligned to BSCE, Fall 2024 batch, Semester 5 (Fall 2026 in progress)
            cur.execute(
                """INSERT INTO student_profiles (user_id, program, program_id, current_semester, admission_batch, is_demo)
                   VALUES (%s, %s, %s, 5, 'Fall 2024', TRUE)
                   ON CONFLICT (user_id) DO UPDATE
                     SET program = EXCLUDED.program,
                         program_id = COALESCE(EXCLUDED.program_id, student_profiles.program_id),
                         current_semester = 5,
                         admission_batch = COALESCE(student_profiles.admission_batch, 'Fall 2024'),
                         is_demo = TRUE""",
                (sid, standard_curriculum.BSCE_NAME, prog_id),
            )

            # Remove obsolete/conflicting demo rows outside the clean BSCE Sem 1-4 set (never touches registrar rows!)
            cur.execute(
                """DELETE FROM course_history
                    WHERE user_id=%s
                      AND source IN ('synthetic', 'seed')
                      AND NOT (course_code = ANY(%s))""",
                (sid, list(valid_codes)),
            )

            inserted = updated = 0
            for sem, code in sem1_to_4:
                term_label = standard_curriculum.SEMESTER_TERMS[sem]
                # Check if a registrar record already exists for this course — never touch it
                cur.execute(
                    "SELECT attempt, source, grade, term FROM course_history WHERE user_id=%s AND course_code=%s ORDER BY attempt",
                    (sid, code),
                )
                existing = cur.fetchall()
                if any(r["source"] == "registrar" for r in existing):
                    continue
                grade = synthetic_grade(sid, code, allow_fail=False)
                if not existing:
                    cur.execute(
                        """INSERT INTO course_history (user_id, course_code, grade, term, attempt, source)
                           VALUES (%s, %s, %s, %s, 1, 'synthetic')
                           ON CONFLICT (user_id, course_code, attempt) DO NOTHING""",
                        (sid, code, grade, term_label),
                    )
                    inserted += cur.rowcount
                else:
                    # Normalize earlier seed/synthetic term to the exact Fall 2024 - Spring 2026 timeline
                    r0 = existing[0]
                    if r0["term"] != term_label or r0["source"] != "synthetic" or r0["grade"] in ("F", "W", "P"):
                        new_grade = grade if r0["grade"] in ("F", "W", "P") else r0["grade"]
                        cur.execute(
                            """UPDATE course_history SET term=%s, grade=%s, source='synthetic'
                                WHERE user_id=%s AND course_code=%s AND attempt=%s""",
                            (term_label, new_grade, sid, code, r0["attempt"]),
                        )
                        updated += cur.rowcount

            # Ensure Semester 5 (Fall 2026) has NO completed grades in course_history (only In Progress enrollments)
            sem5_codes = [code for (sem, code, *_r) in standard_curriculum.BSCE_PLAN_ROWS if sem == 5 and code]
            cur.execute(
                "DELETE FROM course_history WHERE user_id=%s AND source IN ('synthetic', 'seed') AND course_code = ANY(%s)",
                (sid, sem5_codes),
            )

            # Seed Fall 2026 In Progress enrollments (idempotent, only if student has no registered courses for term_now yet)
            enrolled = 0
            if include_enrollments:
                cur.execute(
                    "SELECT COUNT(*) AS n FROM enrollments WHERE user_id=%s AND term=%s AND status='registered'",
                    (sid, term_now),
                )
                if cur.fetchone()["n"] == 0:
                    for code in standard_curriculum.DEMO_FALL_2026_ENROLLMENTS:
                        cur.execute(
                            """INSERT INTO enrollments (user_id, course_code, term, status, channel)
                               SELECT %s, %s, %s, 'registered', 'web'
                                WHERE EXISTS (SELECT 1 FROM courses WHERE course_code=%s AND NOT catalog_only AND is_active)
                                  AND NOT EXISTS (SELECT 1 FROM enrollments WHERE user_id=%s AND course_code=%s AND term=%s AND status='registered')""",
                            (sid, code, term_now, code, sid, code, term_now),
                        )
                        enrolled += cur.rowcount

            # Sync student_course_progress for Semester 5 courses so Degree Plan reflects In Progress cleanly
            if prog_id:
                cur.execute("DELETE FROM student_course_progress WHERE user_id=%s", (sid,))
                cur.execute(
                    """INSERT INTO student_course_progress (user_id, program_course_id, status, basis)
                       SELECT %s, id, 'in_progress', 'demo_assumption'
                         FROM program_courses
                        WHERE program_id=%s AND semester=5 AND kind='course'
                       ON CONFLICT DO NOTHING""",
                    (sid, prog_id),
                )

            report.append({"student_id": sid, "inserted": inserted, "updated": updated, "enrolled_fall_2026": enrolled})
    return {"ok": True, "students": report}


# ── Synthetic term offerings ────────────────────────────────

DAY_PATTERNS = {1: ["M", "T", "W", "Th", "F"], 2: ["MW", "TTh", "WF", "MTh", "TF"], 3: ["MWF", "TTh", "MW", "WF", "MTh", "TF"], 4: ["MTWTh", "MTWF"]}
LECTURE_ROOMS = [f"Lecture Room {i}" for i in range(1, 7)]       # generic labels: no real room is claimed
LAB_ROOMS = [f"Computing Lab {i}" for i in range(1, 5)]
LUNCH = (13 * 60, 14 * 60)


def _starts(length: int) -> list[int]:
    out, t = [], 8 * 60
    while t + length <= 17 * 60:
        if not (t < LUNCH[1] and LUNCH[0] < t + length):
            out.append(t)
        t += 30 if length % 60 else 60
    return out


def _fmt(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def session_plan(course: dict) -> tuple[str, int, int] | None:
    """-> (kind, sessions_per_week_hours, session_minutes) or None for courses without a fixed weekly slot (projects)."""
    code, title = course["course_code"], course.get("title") or ""
    if re.search(r"\bproject\b|\bthesis\b|internship|training", title, re.I):
        return None
    if code.endswith("L"):
        return ("lab", 1, max(2, min(course.get("lab_hours") or 3, 3)) * 60)
    hours = course.get("lecture_hours") or course.get("credit_hours") or 3
    return ("lecture", max(1, min(hours, 4)), 60)


def _candidates(kind: str, hours: int, minutes: int) -> list[list[tuple[str, int, int]]]:
    """Every weekly pattern for one course: lists of (day, start, end)."""
    out = []
    if kind == "lab":
        for d in ["M", "T", "W", "Th", "F"]:
            for st in _starts(minutes):
                out.append([(d, st, st + minutes)])
        return out
    patterns = [(p, 60) for p in DAY_PATTERNS[hours]]
    if hours == 3:                                 # two 90-minute sessions are as common as three 60-minute ones
        patterns = [(p, 90 if len(re.findall(r"Th|M|T|W|F", p)) == 2 else 60) for p in DAY_PATTERNS[3]]
    for p, length in patterns:
        days = re.findall(r"Th|M|T|W|F", p)
        for st in _starts(length):
            out.append([(d, st, st + length) for d in days])
    return out


def _overlaps(a, b) -> bool:
    return any(d1 == d2 and s1 < e2 and s2 < e1 for d1, s1, e1 in a for d2, s2, e2 in b)


def plan_week(courses: list[dict], fixed: list[tuple[str, int, int]] | None = None, busy_rooms: dict[str, list] | None = None) -> dict[str, dict]:
    """Place one cohort's courses (a semester block every student of that semester takes together) so that no lecture or lab overlaps,
    the load is spread across the week and a lab avoids the days of its own lecture. Deterministic greedy choice.

    -> {course_code: {'kind', 'meetings': [(day, start, end)], 'room'}}; courses without a weekly slot are omitted."""
    taken = list(fixed or [])
    rooms = {r: list(v) for r, v in (busy_rooms or {}).items()}
    load = {d: 0 for d in ["M", "T", "W", "Th", "F"]}
    for d, s, e in taken:
        if d in load:
            load[d] += e - s
    placed: dict[str, dict] = {}
    order = sorted(courses, key=lambda c: (c["course_code"].endswith("L"), -(c.get("lecture_hours") or c.get("credit_hours") or 0), c["course_code"]))
    for c in order:
        plan = session_plan(c)
        if not plan:
            continue
        kind, hours, minutes = plan
        pool = LAB_ROOMS if kind == "lab" else LECTURE_ROOMS
        lecture_days = {d for d, _, _ in placed.get(c["course_code"][:-1], {}).get("meetings", [])} if kind == "lab" else set()
        best = None
        for cand in _candidates(kind, hours, minutes):
            if _overlaps(cand, taken):
                continue
            room = next((r for r in pool if not _overlaps(cand, rooms.get(r, []))), None)
            if room is None:
                continue
            new = dict(load)
            for d, s, e in cand:
                new[d] += e - s
            cost = (max(new.values()) * 4 + sum(v * v for v in new.values()) / 60
                    + 3000 * len(lecture_days & {d for d, _, _ in cand})         # a lab on the same day as its own lecture
                    + sum(max(0, s - 15 * 60) for _, s, _ in cand) / 10)          # mild preference for earlier hours
            if best is None or cost < best[0]:
                best = (cost, cand, room)
        if best is None:
            raise ValidationFailed(f"Could not place {c['course_code']} without a clash; the week is full for this cohort.")
        _, cand, room = best
        taken += cand
        rooms.setdefault(room, []).extend(cand)
        for d, s, e in cand:
            load[d] += e - s
        placed[c["course_code"]] = {"kind": kind, "meetings": cand, "room": room}
    return placed


def slot_string(meetings: list[tuple[str, int, int]]) -> str:
    """Same time on every day -> 'MWF 09:00-10:00'; otherwise 'M 09:00-10:30; Th 11:00-12:30'."""
    times = {(s, e) for _, s, e in meetings}
    if len(times) == 1:
        s, e = times.pop()
        return "".join(d for d, _, _ in meetings) + f" {_fmt(s)}-{_fmt(e)}"
    return "; ".join(f"{d} {_fmt(s)}-{_fmt(e)}" for d, s, e in meetings)


def schedule_synthetic_offerings(actor: Actor, program_code: str, semesters: list[int], capacity: int = 50, clear: bool = False) -> dict:
    """Offer the named semesters of a programme this term with generated, clash-free timetables (offering_source='synthetic').

    Courses the academic office already offers are kept as they are and treated as fixed. Instructors and rooms
    are then assigned by app.seed_catalogue (fictional names, department rooms, marked synthetic). With clear=True the generated offerings are
    withdrawn again (only those without registrations; the course keeps its instructor and rooms)."""
    actor.require_scope("academic")
    with db.tx() as cur:
        cur.execute("SELECT program_id, code, name FROM academic_programs WHERE code=%s", (program_code,))
        prog = cur.fetchone()
        if not prog:
            raise NotFound(f"Programme '{program_code}' has no imported degree plan.")
        if clear:
            cur.execute("""UPDATE courses c SET catalog_only=TRUE, slot=NULL, lab_slot=NULL, capacity=0, offering_source=NULL
                           WHERE offering_source='synthetic' AND origin='official'
                             AND course_code IN (SELECT course_code FROM program_courses WHERE program_id=%s AND semester = ANY(%s))
                             AND NOT EXISTS (SELECT 1 FROM enrollments e WHERE e.course_code=c.course_code AND e.status='registered')
                           RETURNING course_code""", (prog["program_id"], semesters))
            cleared = [r["course_code"] for r in cur.fetchall()]
            audit.log(cur, actor, "academic.synthetic_offerings_cleared", "programme", program_code, detail={"courses": cleared})
            return {"ok": True, "cleared": cleared}
        cur.execute("""SELECT course_code, room, lab_room, slot, lab_slot FROM courses WHERE NOT catalog_only AND is_active""")
        busy_rooms: dict[str, list] = {}
        offered = {}
        for r in cur.fetchall():
            offered[r["course_code"]] = r
            for key, room in (("slot", r["room"]), ("lab_slot", r["lab_room"])):
                if room and r[key]:
                    busy_rooms.setdefault(room, []).extend(parse_slot(r[key]))
        result = {}
        for sem in semesters:
            cur.execute("""SELECT pc.course_code, pc.title, pc.credit_hours, pc.lecture_hours, pc.lab_hours FROM program_courses pc
                           JOIN courses c USING (course_code) WHERE pc.program_id=%s AND pc.semester=%s AND pc.track_id IS NULL
                           AND pc.kind='course' ORDER BY pc.id""", (prog["program_id"], sem))
            block = [dict(r) for r in cur.fetchall()]
            fixed, todo = [], []
            for c in block:
                if c["course_code"] in offered:         # an existing offering is kept and must not clash with the new ones
                    fixed += parse_slot(offered[c["course_code"]]["slot"]) + parse_slot(offered[c["course_code"]]["lab_slot"])
                else:
                    todo.append(c)
            placed = plan_week(todo, fixed, busy_rooms)
            for c in todo:
                p = placed.get(c["course_code"])
                slot = slot_string(p["meetings"]) if p else None
                lecture, lab = (None, slot) if p and p["kind"] == "lab" else (slot, None)
                room, lab_room = (None, p["room"]) if p and p["kind"] == "lab" else ((p or {}).get("room"), None)
                cur.execute("""UPDATE courses SET catalog_only=FALSE, is_active=TRUE, slot=%s, lab_slot=%s, capacity=%s, offering_source='synthetic'
                               WHERE course_code=%s AND catalog_only AND offering_source IS NULL""",
                            (lecture, lab, capacity, c["course_code"]))
                if cur.rowcount and p:
                    busy_rooms.setdefault(p["room"], []).extend(p["meetings"])
                result.setdefault(sem, []).append({"course_code": c["course_code"], "slot": slot, "room": p["room"] if p else None,
                                                   "scheduled": bool(cur.rowcount)})
        audit.log(cur, actor, "academic.synthetic_offerings", "programme", program_code, detail={"semesters": semesters})
    # instructors and department rooms for the new offerings, without double-booking anyone (app.seed_catalogue)
    from app import seed_catalogue
    seed_catalogue.complete_catalogue(actor)
    for rows in result.values():
        for r in rows:
            r["room"] = db.query_one("SELECT COALESCE(room, lab_room) AS r FROM courses WHERE course_code=%s", (r["course_code"],))["r"]
    return {"ok": True, "program": program_code, "semesters": result}
