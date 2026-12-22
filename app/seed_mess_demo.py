"""Idempotent realistic mess attendance, meal prices, monthly expenses, and November finalization seeder.

Data provenance:
- All seeded meal prices, attendance entries, and monthly expenses are demonstration data for the
  three G-Cortex demo student accounts (2024405, 2024668, 2024662) and are NOT official GIKI rates.
- Uses the real database schema, unique constraints (`uq_ledger_meal`), and billing service rules
  (`billing.set_rate`, `billing.add_expense`, `billing.finalize_month`).
- Strictly idempotent: re-running never duplicates attendance, expenses, or invoices, never alters
  already-finalized billing periods, and never overwrites administrator-configured prices.
- Never generates future attendance records (December stops at `min(today, 2026-12-22)`).

Run directly:
    PYTHONPATH=. .venv/bin/python -m app.seed_mess_demo
"""
from __future__ import annotations

import datetime
import hashlib
from decimal import Decimal

from app import db
from app.services import billing, clock
from app.services.actor import Actor

DEMO_STUDENTS: tuple[str, ...] = ("2024405", "2024668", "2024662")

# Plausible demonstration hostel meal prices (PKR) — persisted in mess_rates, never hard-coded in UI.
DEMO_MEAL_PRICES_PKR: dict[str, Decimal] = {
    "breakfast": Decimal("150.00"),
    "lunch": Decimal("260.00"),
    "dinner": Decimal("240.00"),
}
DEMO_RATES_EFFECTIVE_FROM = "2026-10-01"

# Demonstration per-IN monthly expense rates used to derive realistic, reproducible monthly totals
# directly from each month's actual valid meal IN count across all students.
OCT_DEMO_COST_PER_IN = Decimal("215.00")
NOV_DEMO_COST_PER_IN = Decimal("225.00")

# Distinct, realistic hostel dining profiles per student (probabilities in [0, 100])
# plus occasional off-campus/weekend days away so no student eats 3 meals every single day.
_PROFILES: dict[str, dict] = {
    "2024405": {
        "probs": {"breakfast": 68, "lunch": 88, "dinner": 86},
        "away": {
            datetime.date(2026, 10, 10), datetime.date(2026, 10, 11),
            datetime.date(2026, 11, 21), datetime.date(2026, 11, 22),
            datetime.date(2026, 12, 13),
        },
    },
    "2024668": {
        "probs": {"breakfast": 35, "lunch": 74, "dinner": 70},
        "away": {
            datetime.date(2026, 10, 17), datetime.date(2026, 10, 18),
            datetime.date(2026, 11, 7), datetime.date(2026, 11, 8),
            datetime.date(2026, 12, 5), datetime.date(2026, 12, 6),
            datetime.date(2026, 12, 18), datetime.date(2026, 12, 19),
        },
    },
    "2024662": {
        "probs": {"breakfast": 82, "lunch": 58, "dinner": 82},
        "away": {
            datetime.date(2026, 10, 24), datetime.date(2026, 10, 25),
            datetime.date(2026, 11, 28), datetime.date(2026, 11, 29),
            datetime.date(2026, 12, 11), datetime.date(2026, 12, 19),
        },
    },
}

# Meal service windows consistent with app.services.mess.current_meal()
# (breakfast < 11:00, lunch 11:00-15:59, dinner >= 16:00)
_MEAL_WINDOWS: dict[str, tuple[int, int]] = {
    "breakfast": (7 * 60 + 35, 9 * 60 + 20),   # 07:35 – 09:20
    "lunch":     (12 * 60 + 40, 14 * 60 + 25),  # 12:40 – 14:25
    "dinner":    (19 * 60 + 25, 21 * 60 + 10),  # 19:25 – 21:10
}


def _hash_int(seed_text: str) -> int:
    return int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:8], 16)


def _should_attend(uid: str, day: datetime.date, meal: str) -> bool:
    prof = _PROFILES[uid]
    if day in prof["away"]:
        return False
    # Slightly lighter breakfast attendance on Sundays
    prob = prof["probs"][meal]
    if meal == "breakfast" and day.weekday() == 6:
        prob = max(20, prob - 15)
    roll = _hash_int(f"gcortex-mess-demo:{uid}:{day.isoformat()}:{meal}") % 100
    return roll < prob


def _meal_timestamp(uid: str, day: datetime.date, meal: str) -> datetime.datetime:
    lo, hi = _MEAL_WINDOWS[meal]
    mins = lo + (_hash_int(f"gcortex-mess-ts:{uid}:{day.isoformat()}:{meal}") % (hi - lo + 1))
    sec = _hash_int(f"gcortex-mess-sec:{uid}:{day.isoformat()}:{meal}") % 60
    return datetime.datetime(day.year, day.month, day.day, mins // 60, mins % 60, sec)


def _date_range(start: datetime.date, end: datetime.date):
    cur = start
    while cur <= end:
        yield cur
        cur += datetime.timedelta(days=1)


def _admin_actor() -> Actor:
    """Resolve an existing mess-capable admin account from the database."""
    row = db.query_one(
        """SELECT u.user_id, u.full_name
             FROM users u
             JOIN admin_scopes s USING (user_id)
            WHERE u.role='admin' AND u.is_active AND s.scope IN ('mess', 'super')
            ORDER BY CASE WHEN u.user_id='ADMIN01' THEN 0 ELSE 1 END, u.user_id
            LIMIT 1"""
    )
    if row:
        return Actor(row["user_id"], "admin", frozenset({"super", "mess"}), "system", row["full_name"])
    return Actor("ADMIN01", "admin", frozenset({"super", "mess"}), "system", "Mess Administration")


def _month_is_finalized(cur, period_start: datetime.date) -> bool:
    cur.execute("SELECT 1 FROM mess_invoices WHERE billing_month=%s LIMIT 1", (period_start,))
    if cur.fetchone():
        return True
    cur.execute(
        "SELECT 1 FROM mess_expenses WHERE period=%s AND status='active' AND finalized_at IS NOT NULL LIMIT 1",
        (period_start,),
    )
    return cur.fetchone() is not None


def seed(
    *,
    dec_end: datetime.date | None = None,
    students: tuple[str, ...] = DEMO_STUDENTS,
) -> dict:
    """Idempotently seed realistic Oct–Dec 2026 mess attendance, meal prices, Oct/Nov expenses,
    and finalized November 2026 monthly bills. December 2026 is always kept open & unfinalized."""
    now = clock.now()
    today = now.date()
    cap_dec = dec_end or min(today, datetime.date(2026, 12, 22))
    if cap_dec > today:
        cap_dec = today

    present = [
        r["user_id"]
        for r in db.query(
            "SELECT user_id FROM users WHERE user_id = ANY(%s) AND role='student' ORDER BY user_id",
            (list(students),),
        )
    ]
    if not present:
        return {"skipped": True, "reason": "no demo students present"}

    admin = _admin_actor()
    inserted_by_month = {"2026-10": 0, "2026-11": 0, "2026-12": 0}
    rates_created: list[str] = []

    # 1. Seed meal prices for categories with no configured rate yet.
    #    If an administrator already configured a meal price whose earliest effective_from is after
    #    DEMO_RATES_EFFECTIVE_FROM (e.g. mid-December), extend that configured price back to
    #    DEMO_RATES_EFFECTIVE_FROM so earlier meals in the billing month are never left unpriced.
    eff_start = datetime.date.fromisoformat(DEMO_RATES_EFFECTIVE_FROM)
    rates_backfilled: list[str] = []
    for meal, price in DEMO_MEAL_PRICES_PKR.items():
        rows = db.query(
            "SELECT rate_id, rate_pkr, effective_from, set_by FROM mess_rates WHERE meal_type=%s ORDER BY effective_from ASC",
            (meal,),
        )
        if not rows:
            with db.tx() as cur:
                cur.execute(
                    """INSERT INTO mess_rates (meal_type, rate_pkr, effective_from, set_by)
                       VALUES (%s, %s, %s, %s)
                       ON CONFLICT (meal_type, effective_from) DO NOTHING""",
                    (meal, price, eff_start, admin.user_id),
                )
                if cur.rowcount:
                    rates_created.append(meal)
        elif rows[0]["effective_from"] > eff_start:
            earliest = rows[0]
            with db.tx() as cur:
                if len(rows) == 1:
                    cur.execute(
                        "UPDATE mess_rates SET effective_from=%s WHERE rate_id=%s",
                        (eff_start, earliest["rate_id"]),
                    )
                else:
                    cur.execute(
                        """INSERT INTO mess_rates (meal_type, rate_pkr, effective_from, set_by)
                           VALUES (%s, %s, %s, %s)
                           ON CONFLICT (meal_type, effective_from) DO NOTHING""",
                        (meal, earliest["rate_pkr"], eff_start, earliest["set_by"] or admin.user_id),
                    )
                rates_backfilled.append(meal)

    # 2. Seed realistic meal IN records for Oct 2026, Nov 2026, and Dec 1..cap_dec 2026.
    #    Skip any finalized month so finalized attendance totals are never mutated on rerun.
    periods = [
        ("2026-10", datetime.date(2026, 10, 1), min(today, datetime.date(2026, 10, 31))),
        ("2026-11", datetime.date(2026, 11, 1), min(today, datetime.date(2026, 11, 30))),
        ("2026-12", datetime.date(2026, 12, 1), cap_dec),
    ]
    with db.tx() as cur:
        for month_key, start_d, end_d in periods:
            if end_d < start_d:
                continue
            if _month_is_finalized(cur, start_d):
                continue
            for uid in present:
                if uid not in _PROFILES:
                    continue
                for day in _date_range(start_d, end_d):
                    for meal in ("breakfast", "lunch", "dinner"):
                        if not _should_attend(uid, day, meal):
                            continue
                        ts = _meal_timestamp(uid, day, meal)
                        if ts > now:
                            continue
                        # Never overwrite or conflict with an existing record for the same (student, date, meal)
                        cur.execute(
                            "SELECT 1 FROM mess_ledger WHERE user_id=%s AND meal_date=%s AND meal_type=%s LIMIT 1",
                            (uid, day, meal),
                        )
                        if cur.fetchone():
                            continue
                        cur.execute(
                            """INSERT INTO mess_ledger (user_id, meal_date, meal_type, status, source, created_at)
                               VALUES (%s, %s, %s, 'consumed', 'turnstile', %s)
                               ON CONFLICT (user_id, meal_date, meal_type, status) DO NOTHING""",
                            (uid, day, meal, ts),
                        )
                        inserted_by_month[month_key] += cur.rowcount

    # 3. Record realistic October 2026 monthly expenses if not already recorded.
    oct_created = False
    if not db.query_one("SELECT 1 FROM mess_expenses WHERE period='2026-10-01' AND status='active'"):
        oct_ins = int(
            db.query_one(
                "SELECT COUNT(*) AS n FROM mess_ledger WHERE status='consumed' AND meal_date BETWEEN '2026-10-01' AND '2026-10-31'"
            )["n"]
        )
        if oct_ins > 0:
            oct_total = (Decimal(oct_ins) * OCT_DEMO_COST_PER_IN).quantize(Decimal("0.01"))
            billing.add_expense(
                admin,
                "2026-10",
                float(oct_total),
                "October 2026 monthly mess food & kitchen expenses",
                total_in_count=oct_ins,
            )
            oct_created = True

    # 4. Record November 2026 monthly expenses (if missing) & finalize November 2026 bills (if not finalized).
    nov_created = False
    nov_finalized = False
    nov_exp = db.query_one("SELECT * FROM mess_expenses WHERE period='2026-11-01' AND status='active'")
    if not nov_exp:
        nov_ins = int(
            db.query_one(
                "SELECT COUNT(*) AS n FROM mess_ledger WHERE status='consumed' AND meal_date BETWEEN '2026-11-01' AND '2026-11-30'"
            )["n"]
        )
        if nov_ins > 0:
            nov_total = (Decimal(nov_ins) * NOV_DEMO_COST_PER_IN).quantize(Decimal("0.01"))
            billing.add_expense(
                admin,
                "2026-11",
                float(nov_total),
                "November 2026 monthly mess food & kitchen expenses",
                total_in_count=nov_ins,
            )
            nov_created = True

    nov_already_final = bool(
        db.query_one("SELECT 1 FROM mess_invoices WHERE billing_month='2026-11-01' LIMIT 1")
        or db.query_one(
            "SELECT 1 FROM mess_expenses WHERE period='2026-11-01' AND status='active' AND finalized_at IS NOT NULL"
        )
    )
    if not nov_already_final and db.query_one("SELECT 1 FROM mess_expenses WHERE period='2026-11-01' AND status='active'"):
        billing.finalize_month(admin, "2026-11")
        nov_finalized = True

    return {
        "students": present,
        "rates_created": rates_created,
        "rates_backfilled": rates_backfilled,
        "attendance_inserted": inserted_by_month,
        "oct_expense_created": oct_created,
        "nov_expense_created": nov_created,
        "nov_finalized": nov_finalized,
        "dec_finalized": False,
    }


if __name__ == "__main__":
    summary = seed()
    print("Mess demo seed complete:", summary)
