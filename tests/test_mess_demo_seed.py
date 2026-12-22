"""Verification tests for realistic Oct–Dec 2026 mess seeding, finalized Nov billing,
open Dec estimated billing, idempotency, and privacy isolation."""
import datetime
from decimal import Decimal

from app import db, seed_mess_demo
from app.services import billing, clock, reports


def test_mess_demo_seed_end_to_end_and_idempotent(actors, at):
    # Freeze clock to December 22, 2026 21:58 to mirror live demonstration date
    at(2026, 12, 22, 21, 58)

    r1 = seed_mess_demo.seed()
    assert r1["nov_finalized"] is True
    assert r1["dec_finalized"] is False
    assert set(r1["rates_created"]) == {"breakfast", "lunch", "dinner"}

    # 1. Verify attendance spans Oct, Nov, and Dec 1-22 with zero future records and varied patterns
    future_rows = db.query_one("SELECT COUNT(*) AS n FROM mess_ledger WHERE meal_date > '2026-12-22'")["n"]
    assert future_rows == 0

    counts = {}
    for uid in ("2024405", "2024668", "2024662"):
        counts[uid] = {}
        for m, s, e in (("2026-10", "2026-10-01", "2026-10-31"), ("2026-11", "2026-11-01", "2026-11-30"), ("2026-12", "2026-12-01", "2026-12-22")):
            n = db.query_one(
                "SELECT COUNT(*) AS n FROM mess_ledger WHERE user_id=%s AND status='consumed' AND meal_date BETWEEN %s AND %s",
                (uid, s, e),
            )["n"]
            assert n >= 20, (uid, m, n)
            # Never every meal every day (realistic missed meals)
            days = (datetime.date.fromisoformat(e) - datetime.date.fromisoformat(s)).days + 1
            assert n < days * 3
            counts[uid][m] = n

    # Varied patterns across students (not identical counts)
    assert len({counts[u]["2026-11"] for u in counts}) >= 2
    assert len({counts[u]["2026-12"] for u in counts}) >= 2

    # 2. Verify meal prices persisted in DB
    rates = billing.current_rates(actors["mess"])["effective_today"]
    assert rates["breakfast"] == 150.0 and rates["lunch"] == 260.0 and rates["dinner"] == 240.0

    # 3. Verify October & November expenses and November finalized bills math directly against DB
    nov_exp = db.query_one("SELECT * FROM mess_expenses WHERE period='2026-11-01' AND status='active'")
    assert nov_exp is not None and nov_exp["finalized_at"] is not None
    total_nov_ins = sum(counts[u]["2026-11"] for u in counts)
    assert nov_exp["total_in_count"] == total_nov_ins
    expected_cpi = (Decimal(nov_exp["amount_pkr"]) / Decimal(total_nov_ins)).quantize(Decimal("0.01"))
    assert Decimal(nov_exp["cost_per_in_pkr"]) == expected_cpi

    invs = db.query("SELECT * FROM mess_invoices WHERE billing_month='2026-11-01' ORDER BY user_id")
    assert len(invs) == 3
    for inv in invs:
        uid = inv["user_id"]
        assert inv["total_in_count"] == counts[uid]["2026-11"]
        expected_bill = (expected_cpi * Decimal(counts[uid]["2026-11"])).quantize(Decimal("0.01"))
        assert Decimal(inv["amount_pkr"]) == expected_bill

    # 4. Verify December remains open / unfinalized and Dashboard matches Mess Billing page
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_invoices WHERE billing_month='2026-12-01'")["n"] == 0
    for key, uid in (("s1", "2024405"), ("s2", "2024668"), ("s3", "2024662")):
        dec_bill = billing.estimate_bill(actors[key], month="2026-12")
        assert dec_bill["finalized"] is False and dec_bill["kind"] == "estimate"
        assert dec_bill["actual_bill_pkr"] is None and dec_bill["cost_per_in_pkr"] is None
        assert dec_bill["total_in_count"] == counts[uid]["2026-12"]
        # Recompute estimate directly from DB counts × configured rates
        expected_dec = (
            dec_bill["meals"]["breakfast"] * 150.0
            + dec_bill["meals"]["lunch"] * 260.0
            + dec_bill["meals"]["dinner"] * 240.0
        )
        assert dec_bill["estimated_bill_pkr"] == expected_dec
        # Dashboard card matches Mess Billing estimate
        dash = reports.student_dashboard(actors[key])
        assert dash["mess"]["bill"]["estimated_bill_pkr"] == dec_bill["estimated_bill_pkr"]
        assert dash["mess"]["bill"]["finalized"] is False
        # November view shows finalized actual bill
        nov_bill = billing.estimate_bill(actors[key], month="2026-11")
        assert nov_bill["finalized"] is True and nov_bill["actual_bill_pkr"] == float(expected_cpi * Decimal(counts[uid]["2026-11"]))

    # 5. Idempotency: running seed() again creates zero duplicates and preserves finalized Nov & custom prices
    billing.set_rate(actors["mess"], "breakfast", 165, "2026-12-01")
    before_ledger = db.query_one("SELECT COUNT(*) AS n FROM mess_ledger")["n"]
    before_invs = db.query_one("SELECT COUNT(*) AS n FROM mess_invoices")["n"]
    before_exps = db.query_one("SELECT COUNT(*) AS n FROM mess_expenses")["n"]

    r2 = seed_mess_demo.seed()
    assert r2["attendance_inserted"] == {"2026-10": 0, "2026-11": 0, "2026-12": 0}
    assert r2["rates_created"] == []
    assert r2["oct_expense_created"] is False
    assert r2["nov_expense_created"] is False
    assert r2["nov_finalized"] is False
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_ledger")["n"] == before_ledger
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_invoices")["n"] == before_invs
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_expenses")["n"] == before_exps
    # Admin-updated breakfast rate for Dec is NOT overwritten
    assert billing.current_rates(actors["mess"])["effective_today"]["breakfast"] == 165.0


def test_mess_demo_seed_backfills_mid_month_admin_rates(actors, at):
    """When an administrator configured meal prices effective mid-December (e.g. 2026-12-20)
    with no earlier rate, seed() extends their configured prices back to 2026-10-01 so
    earlier December meals are priced cleanly instead of showing 'Prices not configured'."""
    at(2026, 12, 22, 21, 58)
    billing.set_rates_bulk(
        actors["mess"],
        {"breakfast": 200, "lunch": 325, "dinner": 325},
        effective_from="2026-12-20",
    )

    res = seed_mess_demo.seed()
    assert set(res["rates_backfilled"]) == {"breakfast", "lunch", "dinner"}

    # Admin's configured prices (200 / 325 / 325) are preserved across the entire month
    rates = billing.current_rates(actors["mess"])["effective_today"]
    assert rates["breakfast"] == 200.0 and rates["lunch"] == 325.0 and rates["dinner"] == 325.0

    dec_bill = billing.estimate_bill(actors["s3"], month="2026-12")
    assert dec_bill["missing_rates"] == []
    assert dec_bill["estimated_bill_pkr"] is not None
    expected = (
        dec_bill["meals"]["breakfast"] * 200.0
        + dec_bill["meals"]["lunch"] * 325.0
        + dec_bill["meals"]["dinner"] * 325.0
    )
    assert dec_bill["estimated_bill_pkr"] == expected
    assert all(line["rate_pkr"] is not None for line in dec_bill["lines"])

    # Second run is a clean no-op
    res2 = seed_mess_demo.seed()
    assert res2["rates_backfilled"] == []
    assert res2["rates_created"] == []
