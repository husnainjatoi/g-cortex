"""Round 4 — estimated monthly mess bills: one shared-cost rule for the student view and the Mess Office listing."""
import pytest

from app import db
from app.services import billing
from app.services.actor import Actor
from app.services.errors import Forbidden
from tests.test_api import client, login
from tests.test_billing import NOV, eat

S = ("2024405", "2024668", "2024662")


def _student(uid):
    return Actor(uid, "student", frozenset(), "web", uid)


def _rows(actors, month="2026-11"):
    o = billing.estimates_overview(actors["mess"], month)
    return o, {r["student_id"]: r for r in o["students"]}


def _agree(actors, month="2026-11"):
    """Every student's own figure equals their row in the Mess Office listing."""
    o, rows = _rows(actors, month)
    for uid, r in rows.items():
        mine = billing.estimate_bill(_student(uid), None, month)
        assert (mine["status"], mine["amount_pkr"], mine["days_consumed"], mine["meals_total"]) == (r["status"], r["amount_pkr"], r["days_consumed"], r["meals_total"]), uid
    return o, rows


def test_cost_is_shared_by_students_with_verified_meals(actors, at):
    billing.add_expense(actors["mess"], "2026-11", 90_000, "food")
    for d in (2, 3, 4):
        eat("2024405", NOV.replace(day=d), "lunch")
    eat("2024405", NOV.replace(day=4), "dinner")
    eat("2024668", NOV.replace(day=5), "breakfast")
    with db.tx() as cur:                                                   # not verified consumption: never counted
        cur.execute("INSERT INTO mess_ledger (user_id, meal_date, meal_type, status, source) VALUES ('2024662','2026-11-06','lunch','no-show','manual'), ('2024662','2026-11-07','lunch','rebated','manual')")
    o, rows = _agree(actors)
    assert (o["total_food_expenditure_pkr"], o["students_using_mess"], o["student_days_total"], o["cost_per_day_pkr"]) == (90_000.0, 2, 4, 22_500.0)
    a, b, c = rows["2024405"], rows["2024668"], rows["2024662"]
    assert (a["status"], a["amount_pkr"], a["days_consumed"], a["meals_total"], a["meals"]) == ("estimated", 67_500.0, 3, 4, {"breakfast": 0, "lunch": 3, "dinner": 1})
    assert (b["status"], b["amount_pkr"], b["meals_total"]) == ("estimated", 22_500.0, 1)          # shared by days in, not per head
    assert (c["status"], c["amount_pkr"], c["meals_total"]) == ("not_participating", 0.0, 0)
    assert a["registration_no"] == "2024405" and a["full_name"]
    assert sum(r["amount_pkr"] for r in o["students"] if r["status"] == "estimated") == 90_000.0
    assert o["counts"]["estimated"] == 2 and o["counts"]["not_participating"] == len(o["students"]) - 2
    s = billing.estimate_bill(actors["s1"])
    assert s["participating"] and s["kind"] == "estimate" and s["invoice"] is None


def test_missing_expenditure_is_unavailable_not_zero(actors, at):
    eat("2024405", NOV.replace(day=2), "lunch")
    o, rows = _agree(actors)
    assert o["total_food_expenditure_pkr"] is None and o["cost_per_day_pkr"] is None and o["estimate_basis"] is None and o["students_using_mess"] == 1
    assert (rows["2024405"]["status"], rows["2024405"]["amount_pkr"]) == ("unavailable", None)       # no expenditure ever recorded: no basis
    assert (rows["2024668"]["status"], rows["2024668"]["amount_pkr"]) == ("not_participating", 0.0)
    assert billing.estimate_bill(actors["s1"])["amount_pkr"] is None


def test_month_without_any_attendance(actors, at):
    billing.add_expense(actors["mess"], "2026-11", 50_000, "food")
    o, rows = _agree(actors)
    assert o["students_using_mess"] == 0 and o["student_days_total"] == 0 and o["cost_per_day_pkr"] is None
    assert all(r["status"] == "not_participating" and r["amount_pkr"] == 0.0 for r in o["students"])


def test_expenditure_correction_updates_every_estimate(actors, at):
    billing.add_expense(actors["mess"], "2026-11", 90_000, "food")
    eat("2024405", NOV.replace(day=2), "lunch"); eat("2024668", NOV.replace(day=2), "lunch"); eat("2024662", NOV.replace(day=3), "dinner")
    assert _agree(actors)[1]["2024405"]["amount_pkr"] == 30_000.0
    billing.correct_expense(actors["mess"], "2026-11", 120_000, "supplier invoice was missing")
    o, rows = _agree(actors)
    assert o["total_food_expenditure_pkr"] == 120_000.0 and all(rows[u]["amount_pkr"] == 40_000.0 for u in S)
    eat("2024662", NOV.replace(day=3), "lunch")                            # a second meal on the same day: still one day in
    assert _agree(actors)[1]["2024662"]["amount_pkr"] == 40_000.0
    eat("2024662", NOV.replace(day=4), "lunch")                            # another day in: 4 student-days -> 30,000 per day
    rows = _agree(actors)[1]
    assert (rows["2024662"]["amount_pkr"], rows["2024405"]["amount_pkr"]) == (60_000.0, 30_000.0)


def test_months_are_independent(actors, at):
    billing.add_expense(actors["mess"], "2026-10", 10_000, "october")
    billing.add_expense(actors["mess"], "2026-11", 60_000, "november")
    eat("2024405", NOV.replace(month=10, day=20), "lunch")
    eat("2024668", NOV.replace(day=2), "lunch")
    oct_, oct_rows = _agree(actors, "2026-10")
    nov, nov_rows = _agree(actors, "2026-11")
    assert (oct_rows["2024405"]["amount_pkr"], oct_rows["2024668"]["status"]) == (10_000.0, "not_participating")
    assert (nov_rows["2024405"]["status"], nov_rows["2024668"]["amount_pkr"]) == ("not_participating", 60_000.0)
    assert oct_["month"] == "2026-10" and nov["label"] == "November 2026"


def test_invoiced_month_shows_invoice_and_deposit_untouched(actors, at):
    with db.tx() as cur:
        cur.execute("UPDATE system_settings SET value='shared_cost' WHERE key='mess_billing_mode'")
    billing.add_expense(actors["mess"], "2026-11", 80_000, "food")
    eat("2024405", NOV.replace(day=2), "lunch"); eat("2024668", NOV.replace(day=2), "lunch")
    keys = ("original_deposit_pkr", "status", "verified_paid_pkr", "deductions_pkr", "refunded_or_reserved_pkr", "refundable_balance_pkr", "transactions")
    dep = lambda: {u: {k: billing.deposit_summary(actors["mess"], u)[k] for k in keys} for u in S}  # noqa: E731
    deposits = dep()
    before = _rows(actors)[1]
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_invoices")["n"] == 0                         # estimates never create invoices
    at(2026, 12, 2)
    billing.generate_monthly_invoices(actors["mess"], "2026-11")
    o, rows = _agree(actors, "2026-11")
    assert rows["2024405"]["status"] == "finalized" and rows["2024405"]["amount_pkr"] == before["2024405"]["amount_pkr"] == 40_000.0
    assert rows["2024405"]["invoice_no"] == "INV-202611-2024405" and rows["2024662"]["status"] == "not_participating"
    assert dep() == deposits and deposits["2024405"]["refundable_balance_pkr"] == 15_000              # deposit is separate: no deduction
    dec, _ = _agree(actors, "2026-12")
    assert dec["estimate_basis"] == "previous" and dec["counts"]["finalized"] == 0


def test_inactive_students_listed_only_when_they_ate(actors, at):
    billing.add_expense(actors["mess"], "2026-11", 1_000, "food")
    eat("2024662", NOV.replace(day=2), "lunch")
    with db.tx() as cur:
        cur.execute("UPDATE users SET is_active=false WHERE user_id IN ('2024662','2024668')")
    _, rows = _rows(actors)
    assert "2024662" in rows and rows["2024662"]["amount_pkr"] == 1_000.0 and not rows["2024662"]["is_active"]
    assert "2024668" not in rows


def test_listing_requires_mess_scope(actors, at):
    for who in ("s1", "fac", "acad"):
        with pytest.raises(Forbidden):
            billing.estimates_overview(actors[who], "2026-11")
    import main
    stu, _ = login(main.app, "u2024405@giki.edu.pk")
    adm, _ = login(main.app, "mess@giki.edu.pk")
    assert stu.get("/api/mess/admin/estimates?month=2026-11").status_code == 403
    assert client(main.app).get("/api/mess/admin/estimates").status_code == 401
    r = adm.get("/api/mess/admin/estimates?month=2026-11")
    assert r.status_code == 200 and r.json()["month"] == "2026-11" and {"students", "counts", "cost_per_day_pkr", "student_days_total", "estimate_basis"} <= r.json().keys()
    assert adm.get("/api/mess/admin/estimates?month=nonsense").status_code in (400, 422)
    mine = stu.get("/api/mess/me/bill?month=2026-11").json()
    assert {"status", "participating", "meals_total"} <= mine.keys()
