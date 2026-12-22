"""End-to-end tests for G-Cortex functional improvements:
- Degree Planning (Priority 1 official + Priority 2 standard BSCE fallback)
- Mess Billing (Admin meal prices -> dynamic student estimates; monthly expenses & Cost-Per-IN finalization -> actual bills)
- Final Mess Clearance removal/restriction for regular students (graduation/admin restricted, historical data preserved)
- Academic Records for all 3 BSCE students (Fall 2024 - Spring 2026 completed + Fall 2026 in progress, demo provenance, privacy)
- Restored & expanded Course Catalog with search/department/category/scope filters and preserved registration rules
"""
import datetime
import pytest

from app import db, seed_academic, standard_curriculum
from app.services import auth, billing, courses, curriculum
from app.services.errors import Forbidden, RuleViolation, ValidationFailed
from tests.test_api import login
from tests.test_billing import NOV, eat


# ── 1. Degree Planning ──────────────────────────────────────

def test_standard_bsce_degree_plan_fallback_when_official_missing(actors):
    """Priority 2: even if official degree plans are deleted/unimported, BSCE students get the standard plan automatically."""
    with db.tx() as cur:
        cur.execute("UPDATE student_profiles SET program_id=NULL")
        cur.execute("DELETE FROM program_courses")
        cur.execute("DELETE FROM academic_programs")

    progs = curriculum.list_programs()
    assert any(p["code"] == "BSCE" and p["source_kind"] == "standard" for p in progs)

    dp = curriculum.degree_progress(actors["s1"])
    assert dp["program"] is not None
    assert dp["program"]["code"] == "BSCE"
    assert dp["program"]["name"] == "BS Computer Engineering"
    assert dp["program"]["source_kind"] == "standard"
    assert dp["program"]["source_url"] is None  # never falsely labelled as an official PDF
    assert len(dp["semesters"]) == 8
    assert dp["credits"]["completed"] > 0
    assert dp["credits"]["total"] >= 130

    # Verify accurate course codes, credits, and prerequisite blocking on upper-level courses
    by_code = {c["course_code"]: c for s in dp["semesters"] for c in s["courses"] if c["course_code"]}
    assert by_code["CE221"]["status"] == "completed"
    assert by_code["CE324"]["credit_hours"] == 3
    assert by_code["CE436"]["status"] == "blocked"
    assert "CE324" in by_code["CE436"]["missing_prerequisites"]


def test_official_degree_plan_takes_priority_over_standard(actors):
    """Priority 1: when an official plan is imported, official provenance wins over standard."""
    with db.tx() as cur:
        cur.execute(
            """UPDATE academic_programs
                  SET source_kind='official',
                      source_url='https://giki.edu.pk/wp-content/uploads/2026/01/Undergraduate-Prospectus-2025.pdf',
                      source_page=52
                WHERE code='BSCE'"""
        )
    try:
        # Calling ensure_standard_bsce_plan must NOT overwrite an official plan
        with db.tx() as cur:
            p = standard_curriculum.ensure_standard_bsce_plan(cur)
            assert p["source_kind"] == "official"
        dp = curriculum.degree_progress(actors["s1"])
        assert dp["program"]["source_kind"] == "official"
        assert "giki.edu.pk" in (dp["program"]["source_url"] or "")
    finally:
        with db.tx() as cur:
            cur.execute("UPDATE academic_programs SET source_kind='standard', source_url=NULL, source_page=NULL WHERE code='BSCE'")


# ── 2. Dynamic Mess Billing (Estimated + Finalized Actual) ──

def test_admin_meal_prices_and_dynamic_student_estimates(actors, at):
    adm, s1, s2, s3 = actors["mess"], actors["s1"], actors["s2"], actors["s3"]

    # Non-negative validation & RBAC
    with pytest.raises(Forbidden):
        billing.set_rates_bulk(s1, {"breakfast": 100, "lunch": 200, "dinner": 250})
    with pytest.raises(ValidationFailed):
        billing.set_rates_bulk(adm, {"breakfast": -10})

    # Record valid meal INs for s1 and s2; s3 has none
    eat("2024405", NOV.replace(day=2), "breakfast")
    eat("2024405", NOV.replace(day=2), "lunch")
    eat("2024405", NOV.replace(day=3), "dinner")
    eat("2024668", NOV.replace(day=2), "lunch")
    # Invalid/non-consumed rows must NOT be counted
    with db.tx() as cur:
        cur.execute("INSERT INTO mess_ledger (user_id, meal_date, meal_type, status, source) VALUES ('2024662','2026-11-02','lunch','no-show','manual')")

    # Before meal prices are configured: graceful unavailable state (never invented)
    b1_unconf = billing.estimate_bill(s1, month="2026-11")
    assert b1_unconf["status"] == "unavailable"
    assert b1_unconf["estimated_bill_pkr"] is None
    assert set(b1_unconf["missing_rates"]) == {"breakfast", "lunch", "dinner"}
    assert b1_unconf["actual_bill_pkr"] is None and b1_unconf["finalized"] is False

    # Admin configures meal prices persistently
    billing.set_rates_bulk(adm, {"breakfast": 120, "lunch": 250, "dinner": 300}, effective_from="2026-11-01")

    # Individual per-student estimates match Σ (Meal Count × Admin Meal Price)
    b1 = billing.estimate_bill(s1, month="2026-11")
    b2 = billing.estimate_bill(s2, month="2026-11")
    b3 = billing.estimate_bill(s3, month="2026-11")
    assert b1["estimated_bill_pkr"] == 120 + 250 + 300 == 670.0
    assert b1["total_in_count"] == 3 and b1["billing_status"] == "estimated" and b1["actual_bill_pkr"] is None
    assert b2["estimated_bill_pkr"] == 250.0 and b2["total_in_count"] == 1
    assert b3["estimated_bill_pkr"] == 0.0 and b3["total_in_count"] == 0 and b3["status"] == "not_participating"

    # Updating meal prices immediately updates subsequent estimates
    billing.set_rates_bulk(adm, {"breakfast": 150, "lunch": 300, "dinner": 350}, effective_from="2026-11-01")
    assert billing.estimate_bill(s1, month="2026-11")["estimated_bill_pkr"] == 150 + 300 + 350 == 800.0


def test_monthly_expenses_cost_per_in_finalization_and_visibility(actors, at):
    """Worked example & visibility rules:
    - Actual bill stays hidden before admin finalization.
    - Cost Per IN = Total Monthly Mess Expenses / Total Monthly Valid IN Count.
    - Student Actual Bill = Cost Per IN × Student's Individual Valid IN Count.
    - Zero-IN months cannot divide by zero.
    """
    adm, s1, s2, s3 = actors["mess"], actors["s1"], actors["s2"], actors["s3"]
    billing.set_rates_bulk(adm, {"breakfast": 100, "lunch": 200, "dinner": 250}, effective_from="2026-11-01")

    # Negative monthly expense rejected
    with pytest.raises(ValidationFailed):
        billing.add_expense(adm, "2026-11", -500, "invalid")

    # Zero valid IN count safely prevented from finalizing (no division-by-zero)
    billing.add_expense(adm, "2026-11", 900_000, "November groceries & gas")
    with pytest.raises(RuleViolation) as exc_zero:
        billing.finalize_month(adm, "2026-11")
    assert exc_zero.value.code == "zero_in_count"

    # Record real valid meal INs for s1 (3 INs) and s2 (1 IN)
    eat("2024405", NOV.replace(day=2), "breakfast")
    eat("2024405", NOV.replace(day=2), "lunch")
    eat("2024405", NOV.replace(day=2), "dinner")
    eat("2024668", NOV.replace(day=3), "lunch")

    # Before finalization: students MUST NOT see actual bill or cost_per_in_pkr
    pre = billing.estimate_bill(s1, month="2026-11")
    assert pre["finalized"] is False and pre["billing_status"] == "estimated"
    assert pre["actual_bill_pkr"] is None and pre["cost_per_in_pkr"] is None
    assert pre["estimated_bill_pkr"] == 550.0  # 100 + 200 + 250

    # Admin verifies worked-example total IN count = 3000 -> Cost Per IN = 900,000 / 3,000 = 300 PKR/IN
    fin = billing.finalize_month(adm, "2026-11", total_in_count=3000)
    assert fin["cost_per_in_pkr"] == 300.0 and fin["created"] == 2

    # After finalization: students see BOTH earlier estimate AND finalized actual bill separately
    post1 = billing.estimate_bill(s1, month="2026-11")
    post2 = billing.estimate_bill(s2, month="2026-11")
    post3 = billing.estimate_bill(s3, month="2026-11")
    assert post1["finalized"] is True and post1["billing_status"] == "finalized"
    assert post1["cost_per_in_pkr"] == 300.0
    assert post1["actual_bill_pkr"] == 900.0  # 3 INs × 300
    assert post1["estimated_bill_pkr"] == 550.0  # earlier meal-price estimate preserved separately
    assert post2["actual_bill_pkr"] == 300.0  # 1 IN × 300
    assert post3["actual_bill_pkr"] == 0.0 and post3["total_in_count"] == 0

    # Persists cleanly across DB connection pool reset (simulating app restart)
    db.reset_pool()
    reloaded = billing.estimate_bill(s1, month="2026-11")
    assert reloaded["actual_bill_pkr"] == 900.0 and reloaded["estimated_bill_pkr"] == 550.0 and reloaded["cost_per_in_pkr"] == 300.0


# ── 3. Final Mess Clearance Removal & Backend Restriction ───

def test_regular_students_blocked_from_final_mess_clearance_but_graduating_and_admin_allowed(actors, at):
    import main
    adm, s1 = actors["mess"], actors["s1"]

    # Regular active student is strictly forbidden on service & HTTP API
    with pytest.raises(Forbidden):
        billing.clearance_preview(s1)
    with pytest.raises(Forbidden):
        billing.request_clearance(s1)

    stu_client, _ = login(main.app, "u2024405@giki.edu.pk")
    assert stu_client.get("/api/mess/me/clearance/preview").status_code == 403
    assert stu_client.post("/api/mess/me/clearance").status_code == 403

    # Normal monthly billing & security deposit still work cleanly
    assert stu_client.get("/api/mess/me/bill").status_code == 200
    assert stu_client.get("/api/mess/me/deposit").status_code == 200

    # AI Assistant no longer exposes request_final_mess_clearance tool to students
    from app.agents.tools.mess_tools import MESS_TOOLS
    assert "request_final_mess_clearance" not in [t.__name__ for t in MESS_TOOLS]

    # When marked graduating by admin, graduation clearance workflow is permitted and preserves records
    auth.update_user(actors["super"], "2024405", enrollment_status="graduating")
    try:
        prev = billing.clearance_preview(s1)
        assert prev["deposit_balance_pkr"] == 15000.0
        req = billing.request_clearance(s1, note="Graduating class")
        assert req["status"] == "requested"
        assert db.query_one("SELECT COUNT(*) AS n FROM mess_clearances WHERE user_id='2024405'")["n"] >= 1
    finally:
        auth.update_user(actors["super"], "2024405", enrollment_status="active")


# ── 4. Academic Records — All Three Students ────────────────

def test_academic_records_all_three_students_timeline_gpa_and_privacy(actors):
    # Ensure Fall 2026 demo enrollments are present (reset_state truncates enrollments before each test)
    seed_academic.seed_bsce_demo_records(["2024405", "2024668", "2024662"], include_enrollments=True)

    cgpas = {}
    for key, uid in (("s1", "2024405"), ("s2", "2024668"), ("s3", "2024662")):
        rec = courses.academic_record(actors[key])
        assert rec["student_id"] == uid
        assert rec["profile"]["program"] == "BS Computer Engineering"
        assert rec["profile"]["current_semester"] == 5
        assert rec["is_demo_record"] is True and rec["unofficial"] is True
        assert rec["source_counts"]["synthetic"] > 0

        terms = {t["term"]: t for t in rec["terms"]}
        assert list(terms.keys()) == ["Fall 2024", "Spring 2025", "Fall 2025", "Spring 2026", "Fall 2026"]
        for completed_term in ("Fall 2024", "Spring 2025", "Fall 2025", "Spring 2026"):
            t = terms[completed_term]
            assert t["status"] == "completed"
            assert t["gpa"] is not None and 1.0 <= t["gpa"] <= 4.0
            assert t["cumulative_cgpa"] is not None
            assert len(t["courses"]) >= 7

        # Fall 2026 is In Progress with NO final grades and NO completed GPA
        fall26 = terms["Fall 2026"]
        assert fall26["status"] == "in_progress"
        assert fall26["gpa"] is None and fall26["cumulative_cgpa"] is None
        assert len(fall26["courses"]) >= 4
        assert all(c["grade"] is None and c["grade_points"] is None and c["status"] == "in_progress" for c in fall26["courses"])
        cgpas[uid] = rec["cgpa"]

    # Distinct deterministic illustrative records across students
    assert len(set(cgpas.values())) >= 2
    # Strict privacy: students cannot view another student's academic record
    with pytest.raises(Forbidden):
        courses.academic_record(actors["s1"], "2024668")


# ── 5. Restored & Expanded Course Catalog ───────────────────

def test_expanded_course_catalog_filters_and_registration_rules(actors):
    s1 = actors["s1"]
    all_courses = courses.list_courses(s1, offered_only=False)
    offered = courses.list_courses(s1, offered_only=True)
    # Restored far beyond the old 12 courses
    assert len(all_courses) >= 50
    assert len(offered) >= 25

    # BSCE courses present with accurate departments & prerequisites
    by_code = {c["course_code"]: c for c in all_courses}
    assert "CE324" in by_code and "CE341" in by_code and "CS311" in by_code and "CE436" in by_code
    assert by_code["CE324"]["department"] == "Faculty of Computer Science and Engineering"

    # Search, category, and department filters work accurately
    ce_search = courses.list_courses(s1, q="Microprocessor")
    assert any(c["course_code"] == "CE324" for c in ce_search)
    fcse_only = courses.list_courses(s1, department="Computer Science")
    assert fcse_only and all("Computer Science" in c["department"] for c in fcse_only)

    # Registration rules remain strictly enforced: CE436 requires CE324 (not yet completed) -> blocked!
    assert by_code["CE436"]["student_status"] == "blocked_prerequisites"
    with pytest.raises(RuleViolation) as exc:
        courses.register(s1, "CE436")
    assert exc.value.code == "prerequisites_unmet"

    # Eligible Semester 5 course CE324 CAN be registered cleanly
    assert by_code["CE324"]["student_status"] == "available"
    reg = courses.register(s1, "CE324")
    assert reg["ok"] is True
