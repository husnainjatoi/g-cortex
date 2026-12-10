"""Admin password-reset workflow in headless Chrome (desktop + mobile): selection, one-time credentials, forced change at next sign-in."""
import json
import os
import subprocess

import pytest

from app.services import auth
from tests.conftest import PASSWORD
from tests.test_frontend_features import server  # noqa: F401  (real uvicorn server against the test DB)
from tests.test_frontend import CHROME, PUPPETEER, ROOT, pytestmark  # noqa: F401


@pytest.fixture
def restore_students():
    yield
    for uid in ("2024668", "2024662"):
        auth.set_password(None, uid, PASSWORD, must_change=False)


@pytest.mark.parametrize("mode", ["desktop", "mobile"])
def test_admin_resets_selected_accounts(server, mode, restore_students):  # noqa: F811
    shots = os.environ.get("UI_SHOTS")
    r = subprocess.run(["node", str(ROOT / "tests/frontend/admin_reset_check.mjs"), server, "dsa@giki.edu.pk", PASSWORD, mode,
                        "2024668", "u2024668@giki.edu.pk", "2024662", *([shots] if shots else [])],
                       capture_output=True, text=True, timeout=180, env={**os.environ, "PUPPETEER": PUPPETEER, "CHROME": CHROME})
    assert r.returncode == 0, r.stderr[-1500:]
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["errors"] == [], o["errors"]
    bad = {k: v for k, v in o["checks"].items() if v is not True}
    assert not bad, bad
    assert o["overflow"] is False
