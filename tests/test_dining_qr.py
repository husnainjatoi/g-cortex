"""Round 4 — dining QR lifecycle: one issuance per student/date/meal, regeneration before scanning, single redemption."""
import datetime
import threading

import psycopg2
import pytest

from app import db
from app.services import billing, clock, mess
from app.services.errors import RuleViolation

from tests.test_api import client, login

S1 = "2024405"


def _freeze(hh=13, mm=0, ss=0, day=25):
    clock.freeze(datetime.datetime(2026, 11, day, hh, mm, ss))


def _exec(sql, params=None):
    with db.tx() as cur:
        cur.execute(sql, params)


def _issuances(user=S1):
    return db.query("SELECT * FROM mess_qr_issuances WHERE user_id=%s ORDER BY issuance_id", (user,))


def _scan(actors, payload, meal="lunch"):
    return mess.verify_entry(actors["mess"], payload, meal)


def test_generate_reuses_issuance_and_totp_still_rotates(actors):
    _freeze(13, 0, 0)
    a = mess.generate_qr(actors["s1"], "lunch")
    parts = a["payload"].split(":")
    assert len(parts) == 5 and parts[:3] == ["GCQR", S1, "lunch"] and parts[4] == a["code"] and len(a["code"]) == 8
    assert a["state"] == "issued" and not a["regenerated"] and a["step_seconds"] == 30
    _freeze(13, 0, 40)                                                    # next TOTP step: same QR issuance, new code
    b = mess.generate_qr(actors["s1"], "lunch")
    assert b["payload"].split(":")[3] == parts[3] and b["code"] != a["code"]
    assert [i["status"] for i in _issuances()] == ["active"]
    assert mess.qr_status(actors["s1"])["meals"][1] == {"meal": "lunch", "state": "issued", "scanned_at": None}


def test_regenerate_invalidates_previous_unscanned_token(actors):
    _freeze()
    old = mess.generate_qr(actors["s1"], "lunch")
    new = mess.generate_qr(actors["s1"], "lunch", regenerate=True)
    assert new["regenerated"] and new["payload"].split(":")[3] != old["payload"].split(":")[3]
    assert [i["status"] for i in _issuances()] == ["superseded", "active"]
    with pytest.raises(RuleViolation) as e:
        _scan(actors, old["payload"])
    assert "replaced" in str(e.value)
    assert _scan(actors, new["payload"])["status"] == "access_granted"
    assert db.query_one("SELECT COUNT(*) AS n FROM audit_log WHERE action='mess.qr_regenerate' AND entity_id=%s", (S1,))["n"] == 1


def test_scanned_meal_blocks_new_codes_and_replay(actors):
    _freeze()
    qr = mess.generate_qr(actors["s1"], "lunch")
    _scan(actors, qr["payload"])
    for regen in (False, True):
        with pytest.raises(RuleViolation) as e:
            mess.generate_qr(actors["s1"], "lunch", regenerate=regen)
        assert e.value.code == "meal_already_redeemed" and e.value.details["state"] == "redeemed" and e.value.details["scanned_at"]
    with pytest.raises(RuleViolation) as e:                                # replay of the redeemed QR, even with a fresh TOTP step
        _scan(actors, qr["payload"])
    assert "already used" in str(e.value)
    iss = _issuances()
    led = db.query("SELECT entry_id FROM mess_ledger WHERE user_id=%s AND status='consumed'", (S1,))
    assert len(iss) == 1 and iss[0]["status"] == "redeemed" and iss[0]["entry_id"] == led[0]["entry_id"] and len(led) == 1
    red = db.query("SELECT * FROM mess_qr_redemptions WHERE user_id=%s", (S1,))
    assert len(red) == 1 and red[0]["issuance_id"] == iss[0]["issuance_id"] and red[0]["entry_id"] == led[0]["entry_id"]
    assert red[0]["meal_date"] == datetime.date(2026, 11, 25)
    st = {m["meal"]: m for m in mess.qr_status(actors["s1"])["meals"]}
    assert st["lunch"]["state"] == "redeemed" and st["lunch"]["scanned_at"] and st["dinner"]["state"] == "available"


def test_expired_code_cannot_be_redeemed(actors):
    _freeze(13, 0, 0)
    qr = mess.generate_qr(actors["s1"], "lunch")
    _freeze(13, 1, 0)                                                     # two steps later: outside the 30 s window (+1 drift step)
    with pytest.raises(RuleViolation) as e:
        _scan(actors, qr["payload"])
    assert "expired" in str(e.value)
    _freeze(13, 0, 0)
    qr2 = mess.generate_qr(actors["s2"], "lunch")
    _freeze(13, 0, 45)                                                    # previous step is still accepted (clock drift)
    assert _scan(actors, qr2["payload"])["status"] == "access_granted"
    # the expired attempt changed nothing: s1's QR is still usable with a current code
    assert [i["status"] for i in _issuances()] == ["active"]
    assert _scan(actors, mess.generate_qr(actors["s1"], "lunch")["payload"])["status"] == "access_granted"


def test_each_meal_and_day_has_its_own_lifecycle(actors):
    _freeze(8, 0)
    _scan(actors, mess.generate_qr(actors["s1"], "breakfast")["payload"], "breakfast")
    _freeze(13, 0)
    lunch = mess.generate_qr(actors["s1"], "lunch")
    assert _scan(actors, lunch["payload"], "lunch")["status"] == "access_granted"
    _freeze(19, 0)
    dinner = mess.generate_qr(actors["s1"], "dinner")
    with pytest.raises(RuleViolation):                                    # a lunch QR never opens dinner
        _scan(actors, lunch["payload"], "dinner")
    assert _scan(actors, dinner["payload"], "dinner")["status"] == "access_granted"
    unused = mess.generate_qr(actors["s2"], "dinner")
    _freeze(13, 0, day=26)                                                # next day: lunch is available again
    assert mess.qr_status(actors["s1"])["meals"][1]["state"] == "available"
    assert _scan(actors, mess.generate_qr(actors["s1"], "lunch")["payload"])["status"] == "access_granted"
    _freeze(19, 0, day=26)
    with pytest.raises(RuleViolation) as e:                               # yesterday's unscanned dinner QR is not valid today
        _scan(actors, unused["payload"], "dinner")
    assert "another day" in str(e.value)
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_ledger WHERE user_id=%s AND status='consumed'", (S1,))["n"] == 4


def test_meal_recorded_by_other_means_blocks_qr_and_anti_passback_kept(actors):
    _freeze()
    qr = mess.generate_qr(actors["s1"], "lunch")
    _exec("INSERT INTO mess_ledger (user_id, meal_date, meal_type, status, source) VALUES (%s,%s,'lunch','consumed','manual')", (S1, clock.today()))
    with pytest.raises(RuleViolation) as e:
        mess.generate_qr(actors["s1"], "lunch", regenerate=True)
    assert e.value.code == "meal_already_redeemed"
    with pytest.raises(RuleViolation) as e:
        _scan(actors, qr["payload"])
    assert "Anti-passback" in str(e.value)
    assert _issuances()[0]["status"] == "active"                          # nothing was half-written by the denied scan
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_qr_redemptions")["n"] == 0


def test_forged_legacy_and_foreign_tokens_rejected(actors):
    _freeze()
    mine = mess.generate_qr(actors["s1"], "lunch")
    theirs = mess.generate_qr(actors["s2"], "lunch")
    _, _, _, tok, code = mine["payload"].split(":")
    _, _, _, other_tok, _ = theirs["payload"].split(":")
    for bad in (f"GCQR:{S1}:lunch:{code}",                                # old four-part format
                f"GCQR:{S1}:lunch:{other_tok}:{code}",                    # someone else's token
                f"GCQR:{S1}:lunch:deadbeefdeadbeef:{code}",               # unknown token
                f"GCQR:{S1}:lunch:{tok}:00000000",                        # wrong TOTP code
                "GCQR:x", "garbage"):
        with pytest.raises(RuleViolation):
            _scan(actors, bad)
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_ledger")["n"] == 0


def test_concurrent_generation_leaves_one_active_issuance(actors):
    _freeze()
    errors, results = [], []

    def go(regen):
        try:
            results.append(mess.generate_qr(actors["s1"], "lunch", regenerate=regen)["payload"])
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=go, args=(i % 2 == 0,)) for i in range(10)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errors and len(results) == 10
    assert [i["status"] for i in _issuances()].count("active") == 1


def test_concurrent_scans_redeem_exactly_once(actors):
    _freeze()
    payload = mess.generate_qr(actors["s1"], "lunch")["payload"]
    out = []

    def scan():
        try:
            out.append(_scan(actors, payload)["status"])
        except RuleViolation:
            out.append("denied")
    ts = [threading.Thread(target=scan) for _ in range(10)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert out.count("access_granted") == 1 and out.count("denied") == 9
    assert db.query_one("SELECT COUNT(*) AS n FROM mess_ledger WHERE user_id=%s", (S1,))["n"] == 1
    assert [i["status"] for i in _issuances()] == ["redeemed"]


def test_concurrent_scan_and_regeneration_cannot_both_succeed(actors):
    """Race the scan of the current QR against regenerations: either the scan wins (and regenerations are refused) or a
    regeneration wins (and the scanned token is rejected as replaced). Never a redeemed meal plus a usable new QR."""
    for attempt in range(5):
        _exec("TRUNCATE mess_qr_issuances, mess_qr_redemptions, mess_ledger RESTART IDENTITY CASCADE")
        _freeze()
        payload = mess.generate_qr(actors["s1"], "lunch")["payload"]
        out = []

        def scan():
            try:
                out.append(_scan(actors, payload)["status"])
            except RuleViolation:
                out.append("scan_denied")

        def regen():
            try:
                mess.generate_qr(actors["s1"], "lunch", regenerate=True); out.append("regenerated")
            except RuleViolation:
                out.append("regen_refused")
        ts = [threading.Thread(target=scan)] + [threading.Thread(target=regen) for _ in range(3)]
        [t.start() for t in ts]; [t.join() for t in ts]
        statuses = [i["status"] for i in _issuances()]
        if "access_granted" in out:                                       # scan first: every regeneration refused
            assert statuses == ["redeemed"] and out.count("regen_refused") == 3
        else:                                                             # a regeneration first: the old token is dead
            assert "redeemed" not in statuses and statuses.count("active") == 1 and out.count("regenerated") == 3


def test_database_constraints_enforce_single_active_and_single_redeemed(actors):
    _freeze()
    mess.generate_qr(actors["s1"], "lunch")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _exec("INSERT INTO mess_qr_issuances (user_id, meal_date, meal, token_id) VALUES (%s,%s,'lunch','manualtoken00001')", (S1, clock.today()))
    _scan(actors, mess.generate_qr(actors["s1"], "lunch")["payload"])
    e = db.query_one("SELECT entry_id FROM mess_ledger WHERE user_id=%s", (S1,))["entry_id"]
    _exec("INSERT INTO mess_ledger (user_id, meal_date, meal_type, status, source) VALUES (%s,%s,'lunch','no-show','manual')", (S1, clock.today()))
    e2 = db.query_one("SELECT entry_id FROM mess_ledger WHERE user_id=%s AND status='no-show'", (S1,))["entry_id"]
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _exec("""INSERT INTO mess_qr_issuances (user_id, meal_date, meal, token_id, status, closed_at, entry_id)
                      VALUES (%s,%s,'lunch','manualtoken00002','redeemed',now(),%s)""", (S1, clock.today(), e2))
    with pytest.raises(psycopg2.errors.CheckViolation):                   # redeemed must point at its ledger entry
        _exec("""INSERT INTO mess_qr_issuances (user_id, meal_date, meal, token_id, status, closed_at)
                      VALUES (%s,%s,'dinner','manualtoken00003','redeemed',now())""", (S1, clock.today()))
    assert e


def test_migration_016_schema():
    cols = {r["column_name"] for r in db.query("SELECT column_name FROM information_schema.columns WHERE table_name='mess_qr_redemptions'")}
    assert {"user_id", "meal", "step", "redeemed_at", "qr_id", "entry_id", "meal_date", "issuance_id"} <= cols
    idx = {r["indexname"] for r in db.query("SELECT indexname FROM pg_indexes WHERE tablename='mess_qr_issuances'")}
    assert {"uq_qr_issuance_active", "uq_qr_issuance_redeemed"} <= idx


def test_qr_lifecycle_over_http(monkeypatch):
    import main
    from app import config
    app = main.app
    _freeze()
    stu, _ = login(app, "u2024668@giki.edu.pk")
    first = stu.get("/api/mess/qr?meal=lunch").json()
    again = stu.get("/api/mess/qr?meal=lunch").json()
    assert first["payload"].split(":")[3] == again["payload"].split(":")[3]
    regen = stu.post("/api/mess/qr/regenerate", json={"meal": "lunch"}).json()
    assert regen["regenerated"] and regen["payload"].split(":")[3] != first["payload"].split(":")[3]
    st = stu.get("/api/mess/qr/status").json()
    assert {m["meal"]: m["state"] for m in st["meals"]}["lunch"] == "issued"
    monkeypatch.setattr(config, "GATE_API_KEY", "test-gate-key")
    gate = client(app)
    hdr = {"X-Gate-Key": "test-gate-key"}
    r = gate.post("/api/mess/verify-entry", json={"payload": first["payload"], "meal": "lunch"}, headers=hdr)
    assert r.status_code == 409 and "replaced" in r.json()["detail"]
    r = gate.post("/api/mess/verify-entry", json={"payload": regen["payload"], "meal": "lunch"}, headers=hdr)
    assert r.status_code == 200 and r.json()["status"] == "access_granted"
    r = gate.post("/api/mess/verify-entry", json={"payload": regen["payload"], "meal": "lunch"}, headers=hdr)
    assert r.status_code == 409
    for call in (lambda: stu.get("/api/mess/qr?meal=lunch"), lambda: stu.post("/api/mess/qr/regenerate", json={"meal": "lunch"})):
        r = call()
        assert r.status_code == 409 and r.json()["code"] == "meal_already_redeemed" and r.json()["details"]["state"] == "redeemed"
    assert {m["meal"]: m["state"] for m in stu.get("/api/mess/qr/status").json()["meals"]} == {"breakfast": "available", "lunch": "redeemed", "dinner": "available"}
    assert stu.get("/api/mess/qr?meal=dinner").status_code == 200          # other meals unaffected
    assert client(app).get("/api/mess/qr/status").status_code == 401
    assert billing.estimate_bill(actors_for("2024668"))["meals"]["lunch"] == 1


def actors_for(uid):
    from app.services.actor import Actor
    return Actor(uid, "student", frozenset(), "web", uid)
