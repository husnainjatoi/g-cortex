"""Estimated & finalized monthly mess bills: consistent across student view and Mess Office listing."""
import pytest

from app import db
from app.services import billing
from app.services.actor import Actor
from app.services.errors import Forbidden
from tests.test_api import client, login
from tests.test_billing import NOV, eat, rates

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
        assert (mine["status"], mine["estimated_bill_pkr"], mine["actual_bill_pkr"], mine["meals_total"]) == (r["status"], r["estimated_bill_pkr"], r["actual_bill_pkr"], r["meals_total"]), uid
    return o, rows


def test_estimates_use_verified_meal_ins_and_admin_prices(actors, at):
    rates(actors, b=100, l=250, d=200)
    billing.add_expense(actors["mess"], "2026-11", 90_000, "food")
    for d in (2, 3, 4):
        eat("2024405", NOV.replace(day=d), "lunch")
    eat("2024405", NOV.replace(day=4), "dinner")
    eat("2024668", NOV.replace(day=5), "breakfast")
    with db.tx() as cur:                                                   # not verified consumption: never counted
        cur.execute("INSERT INTO mess_ledger (user_id, meal_date, meal_type, status, source) VALUES ('2024662','2026-11-06','lunch','no-show','manual'), ('2024662','2026-11-07','lunch','rebated','manual')")
    o, rows = _agree(actors)
    assert (o["total_food_expenditure_pkr"], o["students_using_mess"], o["total_monthly_in_count"]) == (90_000.0, 2, 5)
    a, b, c = rows["2024405"], rows["2024668"], rows["2024662"]
    assert (a["status"], a["estimated_bill_pkr"], a["actual_bill_pkr"], a["meals_total"], a["meals"]) == ("estimated", 950.0, None, 4, {"breakfast": 0, "lunch": 3, "dinner": 1})
    assert (b["status"], b["estimated_bill_pkr"], b["actual_bill_pkr"], b["meals_total"]) == ("estimated", 100.0, None, 1)
    assert (c["status"], c["estimated_bill_pkr"], c["meals_total"]) == ("not_participating", 0.0, 0)
    assert a["registration_no"] == "2024405" and a["full_name"]
    assert o["counts"]["estimated"] == 2 and o["counts"]["not_participating"] == len(o["students"]) - 2
    s = billing.estimate_bill(actors["s1"])
    assert s["participating"] and s["kind"] == "estimate" and s["invoice"] is None and s["actual_bill_pkr"] is None


def test_missing_meal_prices_is_unavailable_not_zero(actors, at):
    eat("2024405", NOV.replace(day=2), "lunch")
    o, rows = _agree(actors)
    assert o["students_using_mess"] == 1
    assert (rows["2024405"]["status"], rows["2024405"]["estimated_bill_pkr"]) == ("unavailable", None)
    assert (rows["2024668"]["status"], rows["2024668"]["estimated_bill_pkr"]) == ("not_participating", 0.0)
    assert billing.estimate_bill(actors["s1"])["estimated_bill_pkr"] is None


def test_month_without_any_attendance(actors, at):
    rates(actors, b=100, l=250, d=200)
    billing.add_expense(actors["mess"], "2026-11", 50_000, "food")
    o, rows = _agree(actors)
    assert o["students_using_mess"] == 0 and o["total_monthly_in_count"] == 0
    assert all(r["status"] == "not_participating" and r["estimated_bill_pkr"] == 0.0 for r in o["students"])


def test_price_and_expense_updates_reflect_in_estimates_and_finalization(actors, at):
    rates(actors, b=100, l=200, d=200)
    eat("2024405", NOV.replace(day=2), "lunch"); eat("2024668", NOV.replace(day=2), "lunch"); eat("2024662", NOV.replace(day=3), "dinner")
    assert _agree(actors)[1]["2024405"]["estimated_bill_pkr"] == 200.0
    billing.set_rates_bulk(actors["mess"], {"breakfast": 120, "lunch": 300, "dinner": 250}, "2026-01-01")
    o, rows = _agree(actors)
    assert (rows["2024405"]["estimated_bill_pkr"], rows["2024668"]["estimated_bill_pkr"], rows["2024662"]["estimated_bill_pkr"]) == (300.0, 300.0, 250.0)
    billing.add_expense(actors["mess"], "2026-11", 900, "food")
    billing.correct_expense(actors["mess"], "2026-11", 1200, "supplier invoice was missing")
    billing.finalize_month(actors["mess"], "2026-11")                                # 1200 / 3 INs = 400 per IN
    o2, rows2 = _agree(actors)
    assert o2["finalized"] is True and o2["cost_per_in_pkr"] == 400.0
    assert all(rows2[u]["actual_bill_pkr"] == 400.0 for u in S)


def test_months_are_independent(actors, at):
    rates(actors, b=100, l=250, d=200)
    billing.add_expense(actors["mess"], "2026-10", 10_000, "october")
    billing.add_expense(actors["mess"], "2026-11", 60_000, "november")
    eat("2024405", NOV.replace(month=10, day=20), "lunch")
    eat("2024668", NOV.replace(day=2), "lunch")
    oct_, oct_rows = _agree(actors, "2026-10")
    nov, nov_rows = _agree(actors, "2026-11")
    assert (oct_rows["2024405"]["estimated_bill_pkr"], oct_rows["2024668"]["status"]) == (250.0, "not_participating")
    assert (nov_rows["2024405"]["status"], nov_rows["2024668"]["estimated_bill_pkr"]) == ("not_participating", 250.0)
    assert oct_["month"] == "2026-10" and nov["label"] == "November 2026"


def test_invoiced_month_shows_invoice_and_deposit_untouched(actors, at):
    rates(actors, b=100, l=250, d=200)
    billing.add_expense(actors["mess"], "2026-11", 80_000, "food")
    eat("2024405", NOV.replace(day=2), "lunch"); eat("2024668", NOV.replace(day=2), "lunch")
    keys = ("original_deposit_pkr", "status", "verified_paid_pkr", "deductions_pkr", "refunded_or_reserved_pkr", "refundable_balance_pkr", "transactions")
    dep = lambda: {u: {k: billing.deposit_summary(actors["mess"], u)[k] for k in keys} for u in S}  # noqa: E731
    deposits = dep()
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_invoices")["n"] == 0                         # estimates never create invoices
    billing.finalize_month(actors["mess"], "2026-11")
    o, rows = _agree(actors, "2026-11")
    assert rows["2024405"]["status"] == "finalized" and rows["2024405"]["actual_bill_pkr"] == 40_000.0
    assert rows["2024405"]["estimated_bill_pkr"] == 250.0
    assert rows["2024405"]["invoice_no"] == "INV-202611-2024405" and rows["2024662"]["status"] == "not_participating"
    assert dep() == deposits and deposits["2024405"]["refundable_balance_pkr"] == 15_000              # deposit is separate: no deduction
    dec, _ = _agree(actors, "2026-12")
    assert dec["finalized"] is False and dec["counts"]["finalized"] == 0


def test_inactive_students_listed_only_when_they_ate(actors, at):
    rates(actors, b=100, l=250, d=200)
    eat("2024662", NOV.replace(day=2), "lunch")
    with db.tx() as cur:
        cur.execute("UPDATE users SET is_active=false WHERE user_id IN ('2024662','2024668')")
    _, rows = _rows(actors)
    assert "2024662" in rows and rows["2024662"]["estimated_bill_pkr"] == 250.0 and not rows["2024662"]["is_active"]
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
    assert r.status_code == 200 and r.json()["month"] == "2026-11" and {"students", "counts", "total_monthly_in_count", "cost_per_in_pkr", "finalized", "estimate_basis"} <= r.json().keys()
    assert adm.get("/api/mess/admin/estimates?month=nonsense").status_code in (400, 422)
    mine = stu.get("/api/mess/me/bill?month=2026-11").json()
    assert {"status", "participating", "meals_total", "estimated_bill_pkr", "actual_bill_pkr", "finalized"} <= mine.keys()
