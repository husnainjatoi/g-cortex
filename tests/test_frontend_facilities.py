"""Round 3 screens in headless Chrome (desktop + mobile): venue finder -> reserve, equipment inventory filters/search -> borrow -> return."""
import json
import os
import subprocess

import pytest

from app import db
from tests.conftest import PASSWORD
from tests.test_frontend_features import server  # noqa: F401  (real uvicorn server against the test DB)
from tests.test_frontend import CHROME, PUPPETEER, ROOT, pytestmark  # noqa: F401


@pytest.mark.parametrize("mode", ["desktop", "mobile"])
def test_venue_finder_and_equipment_inventory(server, mode):  # noqa: F811
    shots = os.environ.get("UI_SHOTS")
    r = subprocess.run(["node", str(ROOT / "tests/frontend/facilities_check.mjs"), server, "u2024405@giki.edu.pk", PASSWORD, mode, *([shots] if shots else [])],
                       capture_output=True, text=True, timeout=180, env={**os.environ, "PUPPETEER": PUPPETEER, "CHROME": CHROME})
    assert r.returncode == 0, r.stderr[-1500:]
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["errors"] == [], o["errors"]
    bad = {k: v for k, v in o["checks"].items() if v is not True}
    assert not bad, bad
    assert o["overflow"] is False
    log = [x["action"] for x in db.query("SELECT action FROM equipment_custody_log WHERE barcode=%s ORDER BY log_id", (o["barcode"],))]
    assert log[-2:] == ["checkout", "return"]                                    # the browser flow went through the real custody lifecycle
