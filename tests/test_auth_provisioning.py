"""Round 5 — initial-password provisioning: preview + confirmation, users' own passwords kept, one-time credentials, no plaintext anywhere."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import db
from app.services import auth
from app.services.errors import Conflict, Forbidden, RuleViolation, Unauthenticated, ValidationFailed
from tests.conftest import PASSWORD

IDS = ("P5S001", "P5S002", "P5S003", "P5F001", "P5F002", "P5S009")


@pytest.fixture(scope="module")
def app():
    import main
    return main.app


def client(app):
    return TestClient(app, base_url="http://testserver")


@pytest.fixture
def accounts(actors):
    """Students/faculty in every credential state: none, temporary (issued, unused), personal (changed by the user), and inactive."""
    with db.tx() as cur:
        for uid, role in (("P5S001", "student"), ("P5S002", "student"), ("P5S003", "student"), ("P5F001", "faculty"), ("P5F002", "faculty"), ("P5S009", "student")):
            cur.execute("INSERT INTO users (user_id, full_name, email, role, is_active) VALUES (%s,%s,%s,%s,%s)",
                        (uid, f"Round5 {uid}", f"{uid.lower()}@giki.edu.pk", role, uid != "P5S009"))
    auth.set_password(None, "P5S002", "Issued1234", must_change=True)                   # temporary
    auth.set_password(None, "P5S003", "Chosen2026x", must_change=False)                # personal
    auth.set_password(None, "P5F002", "FacChosen99", must_change=False)                # personal (faculty)
    yield
    with db.tx() as cur:
        for uid in IDS:
            for t in ("auth_sessions", "notifications", "mess_deposit_transactions", "mess_deposit_accounts", "student_profiles"):
                cur.execute(f"DELETE FROM {t} WHERE user_id=%s", (uid,))
            cur.execute("DELETE FROM users WHERE user_id=%s", (uid,))


def _mine(rows):
    return {r["user_id"]: r for r in rows if r["user_id"] in IDS}


def test_preview_targets_only_accounts_without_a_personal_password(actors, accounts):
    pv = auth.preview_provisioning(actors["super"])
    mine = _mine(pv["accounts"])
    assert set(mine) == {"P5S001", "P5S002", "P5F001"}                                # none / temporary; personal, inactive, admins left out
    assert {m["credential_state"] for m in mine.values()} == {"none", "temporary"}
    assert not any(a["user_id"].startswith("ADM") for a in pv["accounts"]) and pv["overwrites_personal"] == 0
    assert "temporary_password" not in json.dumps(pv) and len(pv["confirmation"]) == 32
    before = db.query("SELECT user_id, password_hash, must_change_password FROM users ORDER BY user_id")
    auth.preview_provisioning(actors["super"], "all")
    assert db.query("SELECT user_id, password_hash, must_change_password FROM users ORDER BY user_id") == before   # preview changes nothing


def test_bulk_run_keeps_passwords_users_have_chosen(actors, accounts):
    pv = auth.preview_provisioning(actors["super"])
    res = auth.run_provisioning(actors["super"], "needs_provisioning", pv["confirmation"])
    creds = {c["user_id"]: c["temporary_password"] for c in res["credentials"]}
    assert {"P5S001", "P5S002", "P5F001"} <= set(creds) and not set(creds) & {"P5S003", "P5F002", "P5S009"}
    assert len(set(creds.values())) == len(creds)                                         # unique within the batch
    assert auth.login("p5s003@giki.edu.pk", "Chosen2026x")[2] is False                     # own passwords still work, no change forced
    assert auth.login("p5f002@giki.edu.pk", "FacChosen99")[2] is False
    with pytest.raises(Unauthenticated):
        auth.login("p5s002@giki.edu.pk", "Issued1234")                                    # the earlier temporary one is replaced
    for uid in ("P5S001", "P5F001"):                                                      # student and faculty: same forced first login
        token, actor, must = auth.login(f"{uid.lower()}@giki.edu.pk", creds[uid])
        assert must is True and actor.must_change
    rows = db.query("SELECT password_hash FROM users WHERE user_id IN ('P5S001','P5S002','P5F001')")
    assert all(r["password_hash"].startswith("scrypt$") for r in rows) and not any(pw in r["password_hash"] for r in rows for pw in creds.values())
    a = db.query_one("SELECT detail FROM audit_log WHERE action='user.provision_bulk' ORDER BY 1 DESC LIMIT 1")
    assert a and not any(pw in json.dumps(a["detail"]) for pw in creds.values())


def test_run_requires_the_current_preview(actors, accounts):
    with pytest.raises(Conflict):
        auth.run_provisioning(actors["super"], "needs_provisioning", "")
    pv = auth.preview_provisioning(actors["super"])
    auth.set_password(None, "P5S001", "NowMine2026", must_change=False)                 # the user acts between preview and run
    with pytest.raises(Conflict) as e:
        auth.run_provisioning(actors["super"], "needs_provisioning", pv["confirmation"])
    assert e.value.code == "preview_stale"
    assert auth.login("p5s001@giki.edu.pk", "NowMine2026")                                # nothing was changed


def test_replacing_own_passwords_needs_explicit_overwrite(actors, accounts):
    pv = auth.preview_provisioning(actors["super"], "selected", ["P5S003", "P5S001"])
    assert pv["counts"] == {"none": 1, "temporary": 0, "personal": 1} and pv["overwrites_personal"] == 1
    with pytest.raises(RuleViolation) as e:
        auth.run_provisioning(actors["super"], "selected", pv["confirmation"], ["P5S003", "P5S001"])
    assert e.value.code == "confirm_overwrite"
    assert auth.login("p5s003@giki.edu.pk", "Chosen2026x")                                # all or nothing
    res = auth.run_provisioning(actors["super"], "selected", pv["confirmation"], ["P5S003", "P5S001"], overwrite_personal=True)
    assert res["replaced_personal"] == 1 and len(res["credentials"]) == 2
    with pytest.raises(Unauthenticated):
        auth.login("p5s003@giki.edu.pk", "Chosen2026x")


def test_selection_with_admin_self_or_unknown_is_refused(actors, accounts):
    pv = auth.preview_provisioning(actors["super"], "selected", ["P5S001", "ADMMESS", "ADMIN01", "NOPE99"])
    assert {e["user_id"]: e["reason"] for e in pv["excluded"]} == {"ADMMESS": "administrator", "ADMIN01": "administrator", "NOPE99": "not found"}
    with pytest.raises(ValidationFailed):
        auth.run_provisioning(actors["super"], "selected", pv["confirmation"], ["P5S001", "ADMMESS", "ADMIN01", "NOPE99"])
    assert db.query_one("SELECT password_hash FROM users WHERE user_id='P5S001'")["password_hash"] is None
    with pytest.raises(ValidationFailed):
        auth.preview_provisioning(actors["super"], "everyone")
    for who in ("mess", "acad", "s1", "fac"):
        with pytest.raises(Forbidden):
            auth.preview_provisioning(actors[who])
        with pytest.raises(Forbidden):
            auth.run_provisioning(actors[who], "needs_provisioning", pv["confirmation"])


def test_http_preview_run_one_time_and_no_plaintext(app, accounts, caplog):
    caplog.set_level(logging.DEBUG)
    adm = client(app)
    assert adm.post("/api/auth/login", json={"email": "dsa@giki.edu.pk", "password": PASSWORD}).status_code == 200
    mess = client(app)
    mess.post("/api/auth/login", json={"email": "mess@giki.edu.pk", "password": PASSWORD})
    assert mess.post("/api/admin/users/provisioning/preview", json={}).status_code == 403
    stu = client(app)
    stu.post("/api/auth/login", json={"email": "u2024405@giki.edu.pk", "password": PASSWORD})
    assert stu.post("/api/admin/users/provisioning", json={"confirmation": "x"}).status_code == 403
    pv = adm.post("/api/admin/users/provisioning/preview", json={"mode": "needs_provisioning"}).json()
    assert adm.post("/api/admin/users/provisioning", json={"mode": "needs_provisioning", "confirmation": "stale"}).status_code == 409
    r = adm.post("/api/admin/users/provisioning", json={"mode": "needs_provisioning", "confirmation": pv["confirmation"]})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    creds = {c["user_id"]: c["temporary_password"] for c in r.json()["credentials"]}
    # never retrievable again: no listing, detail or preview carries a password or hash
    dumps = [adm.get("/api/admin/users").text, adm.get("/api/admin/users?q=P5S001").text,
             adm.post("/api/admin/users/provisioning/preview", json={"mode": "all"}).text]
    for text in dumps:
        assert "password_hash" not in text and "scrypt$" not in text and not any(pw in text for pw in creds.values())
    listed = _mine(adm.get("/api/admin/users").json())
    assert listed["P5S001"]["credential_state"] == "temporary" and listed["P5S003"]["credential_state"] == "personal"
    # first login (student and faculty): forced change, other APIs blocked, session rotated after the change
    for uid in ("P5S001", "P5F001"):
        u = client(app)
        me = u.post("/api/auth/login", json={"email": f"{uid.lower()}@giki.edu.pk", "password": creds[uid]}).json()
        assert me["must_change_password"] is True
        assert u.get("/api/mess/menu").status_code == 403 and u.get("/api/auth/me").status_code == 200
        old_cookie = u.cookies.get("gcortex_session") or next(iter(u.cookies.values()))
        bad = u.post("/api/auth/change-password", json={"current_password": creds[uid], "new_password": "short", "confirm_password": "short"})
        assert bad.status_code == 422                                                     # logged without the submitted value
        ok = u.post("/api/auth/change-password", json={"current_password": creds[uid], "new_password": "Personal2026", "confirm_password": "Personal2026"})
        assert ok.status_code == 200
        assert u.get("/api/mess/menu").status_code == 200
        stale = client(app)
        stale.cookies.set("gcortex_session", old_cookie)
        assert stale.get("/api/auth/me").status_code == 401                               # the pre-change session is gone
    text = caplog.text
    assert not any(pw in text for pw in list(creds.values()) + ["Personal2026", "short\"", PASSWORD])
    audit = json.dumps([r["detail"] for r in db.query("SELECT detail FROM audit_log WHERE detail IS NOT NULL")], default=str)
    assert not any(pw in audit for pw in list(creds.values()) + ["Personal2026", "Chosen2026x"])


def test_cli_previews_and_only_runs_with_yes(accounts, capsys, tmp_path, monkeypatch):
    from app import cli
    monkeypatch.chdir(tmp_path)
    cli.main(["provision-all"])
    out = capsys.readouterr().out
    assert "Preview only" in out and "P5S001" in out and "P5S003" not in out
    assert db.query_one("SELECT password_hash FROM users WHERE user_id='P5S001'")["password_hash"] is None
    with pytest.raises(SystemExit):
        cli.main(["reset-initial", "P5S003"])                                             # a personal password needs --yes
    assert auth.login("p5s003@giki.edu.pk", "Chosen2026x")
    capsys.readouterr()
    cli.main(["provision-all", "--yes"])
    out = capsys.readouterr().out
    assert "P5S001" in out and "P5F001" in out and "shown once" in out and "P5S003" not in out
    assert auth.login("p5f002@giki.edu.pk", "FacChosen99")[2] is False
    assert list(tmp_path.iterdir()) == []                                                 # nothing written to disk
    for uid in ("2024405", "2024668", "2024662", "FAC001", "FAC002"):                    # shared test accounts are personal: untouched
        assert auth.login(db.query_one("SELECT email FROM users WHERE user_id=%s", (uid,))["email"], PASSWORD)
