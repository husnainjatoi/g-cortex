"""Courses -> Ask GIKI in headless Chrome (desktop + mobile) against the real API and the test database.

The server runs without model or embedding credentials, so the answer is the deterministic extractive one built from the
verbatim official passages seeded below; the page contract (one answer, inline official link, collapsed sources) is the same.
"""
import json
import os
import socket
import subprocess
import sys
import time

import pytest

from app import db
from tests.conftest import PASSWORD, TEST_URL
from tests.test_ask_giki import BASE, HB23, UG25, X, _source
from tests.test_frontend import CHROME, PUPPETEER, ROOT, pytestmark  # noqa: F401  (skip when Chrome / puppeteer are missing)


@pytest.fixture(scope="module")
def seeded(database):
    with db.tx() as cur:
        cur.execute("UPDATE knowledge_sources SET status='removed' WHERE url NOT LIKE %s AND status='active'", (BASE + "%",))
        _source(cur, HB23, "GIK Institute Student Handbook 2023 24 General Rules Policies and Disicpline", "student_handbook", "2023-24",
                [X["handbook_add_drop"], X["handbook_withdraw"], X["handbook_attendance"]])
        _source(cur, UG25, "Undergraduate Prospectus 2025", "ug_prospectus", "2025", [X["prospectus_change"]])
    yield
    with db.tx() as cur:
        cur.execute("DELETE FROM knowledge_sources WHERE url LIKE %s", (BASE + "%",))
        cur.execute("UPDATE knowledge_sources SET status='active' WHERE status='removed' AND error IS NULL")


@pytest.fixture(scope="module")
def server(seeded):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    env = {**os.environ, "DATABASE_URL": TEST_URL, "BACKGROUND_JOBS": "false", "LOGIN_IP_LIMIT": "1000",
           "GOOGLE_API_KEY": "", "GEMINI_API_KEY": "", "ASK_GIKI_SYNTHESIS": "false"}       # no external calls from this server
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "main:app", "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.3).close(); break
        except OSError:
            time.sleep(0.2)
    yield f"http://127.0.0.1:{port}"
    p.terminate(); p.wait(10)


@pytest.mark.parametrize("mode", ["desktop", "mobile"])
def test_ask_giki_page(server, mode):
    shots = os.environ.get("UI_SHOTS")
    r = subprocess.run(["node", str(ROOT / "tests/frontend/ask_giki_check.mjs"), server, "u2024405@giki.edu.pk", PASSWORD, mode, *([shots] if shots else [])],
                       capture_output=True, text=True, timeout=180, env={**os.environ, "PUPPETEER": PUPPETEER, "CHROME": CHROME})
    assert r.returncode == 0, r.stderr[-1500:]
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["errors"] == [], o["errors"]
    bad = {k: v for k, v in o["checks"].items() if v is not True}
    assert not bad, bad
    assert o["overflow"] is False
