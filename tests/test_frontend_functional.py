"""End-to-end headless Chrome checks (desktop + mobile) for all 5 functional improvements."""
import datetime
import json
import os
import subprocess

import pytest

from app import db
from app.services import billing
from tests.conftest import PASSWORD
from tests.test_frontend import CHROME, PUPPETEER, ROOT, pytestmark  # noqa: F401
from tests.test_frontend_features import server  # noqa: F401


@pytest.fixture
def functional_seed(actors):
    today = datetime.date.today()
    for meal, price in (("breakfast", 100), ("lunch", 250), ("dinner", 200)):
        billing.set_rate(actors["mess"], meal, price, "2026-01-01")
    d1, d2 = today.replace(day=1), today.replace(day=2) if today.day >= 2 else today.replace(day=1)
    with db.tx() as cur:
        for uid, day, meal in (("2024405", d1, "lunch"), ("2024405", d1, "dinner"), ("2024405", d2, "lunch")):
            cur.execute(
                "INSERT INTO mess_ledger (user_id, meal_date, meal_type, status, source) VALUES (%s,%s,%s,'consumed','turnstile') ON CONFLICT DO NOTHING",
                (uid, day, meal),
            )
    # Seed Fall 2026 enrollments for 2024405 so In Progress semester renders live registered courses
    from app import standard_curriculum
    with db.tx() as cur:
        for code in standard_curriculum.DEMO_FALL_2026_ENROLLMENTS:
            cur.execute(
                "INSERT INTO enrollments (user_id, course_code, term, status) VALUES ('2024405', %s, 'Fall 2026', 'registered') ON CONFLICT DO NOTHING",
                (code,),
            )


@pytest.mark.parametrize("mode", ["desktop", "mobile"])
def test_functional_improvements_e2e_browser(server, functional_seed, mode):  # noqa: F811
    shots = os.environ.get("UI_SHOTS")
    r = subprocess.run(
        ["node", str(ROOT / "tests/frontend/functional_check.mjs"), server, "u2024405@giki.edu.pk", "mess@giki.edu.pk", PASSWORD, mode, *([shots] if shots else [])],
        capture_output=True, text=True, timeout=240, env={**os.environ, "PUPPETEER": PUPPETEER, "CHROME": CHROME},
    )
    assert r.returncode == 0, r.stderr[-1500:]
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["errors"] == [], o["errors"]
    bad = {k: v for k, v in o["checks"].items() if v is not True}
    assert not bad, bad
    assert o["overflow"] is False
