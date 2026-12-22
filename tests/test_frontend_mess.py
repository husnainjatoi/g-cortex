"""Round 4 Mess screens in headless Chrome (desktop + mobile): Dining QR lifecycle and estimated monthly bills."""
import json
import os
import subprocess

import pytest

from app import db
from tests.conftest import PASSWORD
from tests.test_frontend_features import server  # noqa: F401  (real uvicorn server against the test DB)
from tests.test_frontend import CHROME, PUPPETEER, ROOT, pytestmark  # noqa: F401


def run(server, mode, scenario):  # noqa: F811
    shots = os.environ.get("UI_SHOTS")
    r = subprocess.run(["node", str(ROOT / "tests/frontend/mess_check.mjs"), server, "u2024405@giki.edu.pk", "mess@giki.edu.pk", PASSWORD, mode, scenario,
                        *([shots] if shots else [])], capture_output=True, text=True, timeout=240, env={**os.environ, "PUPPETEER": PUPPETEER, "CHROME": CHROME})
    assert r.returncode == 0, r.stderr[-1500:]
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["errors"] == [], o["errors"]
    bad = {k: v for k, v in o["checks"].items() if v is not True}
    assert not bad, bad
    return o


@pytest.mark.parametrize("mode", ["desktop", "mobile"])
def test_dining_qr_lifecycle_in_browser(server, mode):  # noqa: F811
    run(server, mode, "qr")
    iss = db.query("SELECT status FROM mess_qr_issuances WHERE user_id='2024405' AND meal='dinner' ORDER BY issuance_id")
    assert [i["status"] for i in iss] == ["superseded", "redeemed"]
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_ledger WHERE user_id='2024405' AND meal_type='dinner' AND status='consumed'")["n"] == 1


@pytest.fixture
def billing_month(actors):
    import datetime
    from app.services import billing
    today = datetime.date.today()
    for meal, price in (("breakfast", 100), ("lunch", 250), ("dinner", 200)):
        billing.set_rate(actors["mess"], meal, price, "2026-01-01")
    billing.add_expense(actors["mess"], today.strftime("%Y-%m"), 90_000, "food")
    d1, d2 = today.replace(day=1), today.replace(day=2) if today.day >= 2 else today.replace(day=1)
    with db.tx() as cur:
        for uid, day, meal in (("2024405", d1, "lunch"), ("2024405", d1, "dinner"), ("2024405", d2, "lunch"), ("2024668", d1, "breakfast")):
            cur.execute("INSERT INTO mess_ledger (user_id, meal_date, meal_type, status, source) VALUES (%s,%s,%s,'consumed','turnstile') ON CONFLICT DO NOTHING", (uid, day, meal))
    return today.strftime("%Y-%m")


@pytest.mark.parametrize("mode", ["desktop", "mobile"])
def test_estimated_bills_student_and_admin(server, billing_month, mode):  # noqa: F811
    run(server, mode, "bill")
