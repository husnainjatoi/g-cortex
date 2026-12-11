"""Initial-credential policy (owner decision 2026-12-10): random temporary passwords for students and faculty, shown once; admin bootstrap
password; mandatory first-login change (enforced server-side); session rotation; rate limiting; friendly errors."""
import os
import re

import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.services import auth
from app.services.errors import Forbidden, ValidationFailed
from tests.conftest import PASSWORD

TEMP = {}


@pytest.fixture(scope="module")
def app():
    import main
    return main.app


def client(app, raise_exc=True):
    return TestClient(app, base_url="http://testserver", raise_server_exceptions=raise_exc)


@pytest.fixture
def new_accounts(actors):
    """A student, a faculty member (random temporary passwords) and an administrator (bootstrap password), all on initial credentials."""
    s = auth.create_user(actors["super"], user_id="INI001", full_name="Initial Student", email="ini1@giki.edu.pk", role="student", date_of_birth="2000-01-23", use_initial_password=True)
    f = auth.create_user(actors["super"], user_id="INIF01", full_name="Initial Faculty", email="inif@giki.edu.pk", role="faculty", use_initial_password=True)
    a = auth.create_user(actors["super"], user_id="INIA01", full_name="Initial Admin", email="inia@giki.edu.pk", role="admin", scopes=["super"], use_initial_password=True)
    TEMP.update({"ini1@giki.edu.pk": s["temporary_password"], "inif@giki.edu.pk": f["temporary_password"], "inia@giki.edu.pk": config.ADMIN_INITIAL_PASSWORD})
    assert "temporary_password" not in a                                  # administrators use the bootstrap credential, nothing is generated
    yield
    with db.tx() as cur:
        for u in ("INI001", "INIF01", "INIA01"):
            cur.execute("DELETE FROM auth_sessions WHERE user_id=%s", (u,)); cur.execute("DELETE FROM notifications WHERE user_id=%s", (u,))
            cur.execute("DELETE FROM mess_deposit_accounts WHERE user_id=%s", (u,)); cur.execute("DELETE FROM student_profiles WHERE user_id=%s", (u,))
            cur.execute("DELETE FROM admin_scopes WHERE user_id=%s", (u,)); cur.execute("DELETE FROM users WHERE user_id=%s", (u,))


def test_temporary_passwords_are_random_unique_and_not_personal(new_accounts):
    many = {auth.generate_initial_password() for _ in range(300)}
    assert len(many) == 300
    for pw in list(many)[:50]:
        assert len(pw) == 12 and re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw)
        assert not set(pw) & set("0O1lI")                                   # unambiguous when read from the screen
        auth.validate_password_strength(pw)
    assert TEMP["ini1@giki.edu.pk"] != TEMP["inif@giki.edu.pk"]
    for derived in ("20000123", "INI001", "ini1", "2000-01-23"):            # nothing derived from DOB, ID or email
        assert derived not in TEMP["ini1@giki.edu.pk"]
    assert auth.initial_password_for("student", "2000-01-23") is None and auth.initial_password_for("admin") == config.ADMIN_INITIAL_PASSWORD
    stored = db.query_one("SELECT password_hash FROM users WHERE user_id='INI001'")["password_hash"]
    assert stored.startswith("scrypt$") and TEMP["ini1@giki.edu.pk"] not in stored


@pytest.mark.parametrize("email", ["ini1@giki.edu.pk", "inif@giki.edu.pk", "inia@giki.edu.pk"])
def test_first_login_with_initial_credentials_forces_change(app, new_accounts, email):
    c = client(app)
    me = c.post("/api/auth/login", json={"email": email, "password": TEMP[email]}).json()
    assert me["must_change_password"] is True
    # EVERY API except logout / me / change-password is refused server-side while the initial password is in use
    for method, path, body in [("get", "/api/portal/dashboard", None), ("get", "/api/courses", None), ("get", "/api/mess/me/bill", None), ("get", "/api/req/venues", None),
                               ("get", "/api/admin/users", None), ("get", "/api/portal/notifications", None), ("post", "/api/orchestrator/chat", {"message": "hello"}),
                               ("post", "/api/courses/CS271/register", {}), ("get", "/api/req/equipment", None), ("get", "/api/admin/reports/overview", None)]:
        r = getattr(c, method)(path, **({"json": body} if body is not None else {}))
        assert r.status_code == 403 and r.json()["code"] == "password_change_required", (path, r.status_code, r.text)
    assert c.get("/api/auth/me").status_code == 200
    assert db.query_one("SELECT COUNT(*) AS n FROM enrollments")["n"] == 0                        # the direct API call changed nothing


def test_password_change_validation_and_success(app, new_accounts):
    temp = TEMP["ini1@giki.edu.pk"]
    c = client(app)
    c.post("/api/auth/login", json={"email": "ini1@giki.edu.pk", "password": temp})
    def attempt(cur, new, conf=None):
        return c.post("/api/auth/change-password", json={"current_password": cur, "new_password": new, "confirm_password": conf if conf is not None else new})
    assert attempt("wrong-one-1", "Fresh-pass-77").status_code == 403
    r = attempt(temp, "Fresh-pass-77", "Different-pass-1"); assert r.status_code == 422 and "do not match" in r.json()["detail"]
    r = attempt(temp, "short1"); assert r.status_code == 422 and "at least 8" in r.json()["detail"]
    r = attempt(temp, "onlyletters"); assert r.status_code == 422
    r = attempt(temp, temp); assert r.status_code == 422                                         # the temporary password cannot be kept
    r = attempt(temp, "Fresh-pass-77")
    assert r.status_code == 200 and r.json()["must_change_password"] is False
    assert c.get("/api/portal/dashboard").status_code == 200                                      # normal access with the rotated session
    assert client(app).post("/api/auth/login", json={"email": "ini1@giki.edu.pk", "password": temp}).status_code == 401
    ok = client(app).post("/api/auth/login", json={"email": "ini1@giki.edu.pk", "password": "Fresh-pass-77"})
    assert ok.status_code == 200 and ok.json()["must_change_password"] is False
    row = db.query_one("SELECT password_hash, must_change_password FROM users WHERE user_id='INI001'")
    assert row["password_hash"].startswith("scrypt$") and "Fresh-pass-77" not in row["password_hash"] and row["must_change_password"] is False
    # the administrator bootstrap password is not reusable either
    a = client(app); a.post("/api/auth/login", json={"email": "inia@giki.edu.pk", "password": config.ADMIN_INITIAL_PASSWORD})
    bad = config.ADMIN_INITIAL_PASSWORD
    assert a.post("/api/auth/change-password", json={"current_password": bad, "new_password": bad, "confirm_password": bad}).status_code == 422
    assert a.post("/api/auth/change-password", json={"current_password": bad, "new_password": "Admin-new-pass-5", "confirm_password": "Admin-new-pass-5"}).status_code == 200
    assert a.get("/api/admin/users").status_code == 200


def test_old_sessions_are_revoked_on_password_change(app, new_accounts):
    temp = TEMP["inif@giki.edu.pk"]
    first, second = client(app), client(app)
    first.post("/api/auth/login", json={"email": "inif@giki.edu.pk", "password": temp}); second.post("/api/auth/login", json={"email": "inif@giki.edu.pk", "password": temp})
    assert first.post("/api/auth/change-password", json={"current_password": temp, "new_password": "Faculty-new-9", "confirm_password": "Faculty-new-9"}).status_code == 200
    assert second.get("/api/auth/me").status_code == 401                                           # other session rotated out


def test_no_password_material_in_audit_or_responses(app, new_accounts, actors):
    temp = TEMP["ini1@giki.edu.pk"]
    c = client(app)
    r = c.post("/api/auth/login", json={"email": "ini1@giki.edu.pk", "password": temp})
    c.post("/api/auth/change-password", json={"current_password": temp, "new_password": "Fresh-pass-77", "confirm_password": "Fresh-pass-77"})
    reset = auth.provision_initial_password(actors["super"], "INIF01")["temporary_password"]
    blob = str(r.json()) + str(db.query("SELECT detail, entity_id FROM audit_log WHERE actor_id IN ('INI001','INIF01','ADMIN01') OR entity_id IN ('INI001','INIF01')"))
    blob += str(auth.list_users(actors["super"])) + str(auth.get_user(actors["super"], "INIF01"))
    for secret in (temp, "Fresh-pass-77", reset, config.ADMIN_INITIAL_PASSWORD):
        assert secret not in blob
    assert "password_hash" not in blob and "scrypt$" not in blob                                  # stored passwords can never be retrieved


def test_reset_issues_a_new_random_password_once(app, new_accounts, actors):
    c = client(app)
    c.post("/api/auth/login", json={"email": "inif@giki.edu.pk", "password": TEMP["inif@giki.edu.pk"]})
    with db.tx() as cur:
        cur.execute("UPDATE users SET failed_logins=5, locked_until=now() + interval '1 hour' WHERE user_id='INIF01'")
    first = auth.provision_initial_password(actors["super"], "INIF01")
    assert set(first) == {"user_id", "full_name", "email", "role", "temporary_password"} and first["temporary_password"] != TEMP["inif@giki.edu.pk"]
    assert c.get("/api/auth/me").status_code == 401                                                # signed out everywhere
    row = db.query_one("SELECT must_change_password, failed_logins, locked_until FROM users WHERE user_id='INIF01'")
    assert row["must_change_password"] is True and row["failed_logins"] == 0 and row["locked_until"] is None
    second = auth.provision_initial_password(actors["super"], "INIF01")["temporary_password"]
    assert auth.login("inif@giki.edu.pk", second)[2] is True                                       # the latest one works and must be changed
    with pytest.raises(Exception):
        auth.login("inif@giki.edu.pk", first["temporary_password"])                                 # the previous one no longer does


def test_provisioning_never_touches_administrators_or_the_caller(actors, new_accounts):
    admin_hash = db.query_one("SELECT password_hash FROM users WHERE user_id='ADMIN01'")["password_hash"]
    with pytest.raises(ValidationFailed):
        auth.provision_initial_passwords(actors["super"], ["INI001", "INIA01"])                    # one administrator in the list ...
    assert auth.login("ini1@giki.edu.pk", TEMP["ini1@giki.edu.pk"])                                # ... and nothing at all was changed
    with pytest.raises(ValidationFailed):
        auth.provision_initial_password(actors["super"], "ADMIN01")
    pv = auth.preview_provisioning(actors["super"], "all")
    res = auth.run_provisioning(actors["super"], "all", pv["confirmation"], overwrite_personal=True)
    ids = {c["user_id"] for c in res["credentials"]}
    assert {"INI001", "INIF01", "2024405", "FAC001"} <= ids and not ids & {"ADMIN01", "INIA01", "ADMACAD", "ADMMESS", "ADMREQ"}
    assert db.query_one("SELECT password_hash FROM users WHERE user_id='ADMIN01'")["password_hash"] == admin_hash
    assert len({c["temporary_password"] for c in res["credentials"]}) == len(res["credentials"])  # unique per account
    assert auth.preview_provisioning(actors["super"])["counts"]["none"] == 0                       # everyone has one now
    for uid in ("2024405", "2024668", "2024662", "FAC001", "FAC002"):                              # restore the shared test accounts
        auth.set_password(None, uid, PASSWORD, must_change=False)


def test_only_super_admin_can_reset_initial_credentials(app, actors, new_accounts):
    for who in ("mess", "acad", "s1", "fac"):
        with pytest.raises(Forbidden):
            auth.provision_initial_password(actors[who], "INI001")
    c = client(app)
    assert c.post("/api/auth/login", json={"email": "mess@giki.edu.pk", "password": PASSWORD}).status_code == 200
    assert c.post("/api/admin/users/reset-initial-passwords", json={"user_ids": ["INI001"]}).status_code == 403
    s = client(app)
    s.post("/api/auth/login", json={"email": "dsa@giki.edu.pk", "password": PASSWORD})
    assert s.post("/api/admin/users/reset-initial-passwords", json={"user_ids": ["INI001", "INIF01"]}).status_code == 409  # several: preview first
    pv = s.post("/api/admin/users/provisioning/preview", json={"mode": "selected", "user_ids": ["INI001", "INIF01"]}).json()
    r = s.post("/api/admin/users/reset-initial-passwords", json={"user_ids": ["INI001", "INIF01"], "confirmation": pv["confirmation"]})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    creds = {x["user_id"]: x["temporary_password"] for x in r.json()["credentials"]}
    assert auth.login("ini1@giki.edu.pk", creds["INI001"])[2] is True
    assert s.post("/api/admin/users/INIA01/reset-initial-password").status_code == 422             # administrators refused over HTTP too
    made = s.post("/api/admin/users", json={"user_id": "INI777", "full_name": "Made Here", "email": "ini777@giki.edu.pk", "role": "student"})
    try:
        assert made.status_code == 200 and made.headers["cache-control"] == "no-store" and len(made.json()["temporary_password"]) == 12
    finally:
        with db.tx() as cur:
            for t in ("auth_sessions", "mess_deposit_transactions", "mess_deposit_accounts", "student_profiles"):
                cur.execute(f"DELETE FROM {t} WHERE user_id='INI777'")
            cur.execute("DELETE FROM users WHERE user_id='INI777'")


def test_cli_has_no_file_output():
    import inspect
    from app import cli
    assert "--output" not in inspect.getsource(cli) and "open(" not in inspect.getsource(cli)   # credentials only ever go to the terminal


def test_login_rate_limiting(app, monkeypatch):
    from app import config
    from app.api import auth_router
    monkeypatch.setattr(config, "LOGIN_IP_LIMIT", 4); auth_router._attempts.clear()
    c = client(app)
    codes = [c.post("/api/auth/login", json={"email": "ghost@giki.edu.pk", "password": "bad-pass-1"}).status_code for _ in range(6)]
    assert codes[:4] == [401] * 4 and codes[4:] == [429, 429]
    assert client(app).post("/api/auth/login", json={"email": "u2024405@giki.edu.pk", "password": PASSWORD}).status_code == 429     # blocked IPs stay blocked for the window
    assert "wait" in c.post("/api/auth/login", json={"email": "x@y.pk", "password": "p"}).json()["detail"].lower()
    auth_router._attempts.clear()


# ── friendly errors ─────────────────────────────────────────

def test_validation_errors_are_plain_language(app, actors):
    c = client(app); c.post("/api/auth/login", json={"email": "u2024405@giki.edu.pk", "password": PASSWORD})
    r = c.post("/api/req/venues/recommend", json={"description": "a", "attendees": 10})
    assert r.status_code == 422 and r.json()["detail"] == "Please enter a description containing at least 3 characters."
    assert r.json()["fields"] == {"description": "Please enter a description containing at least 3 characters."}
    r = c.post("/api/req/venues/recommend", json={})
    assert r.status_code == 422 and r.json()["detail"].startswith("Some of the information you entered is missing or invalid")
    assert "Please fill in the description." in r.json()["messages"] and "Please fill in the number of participants." in r.json()["messages"]
    r = c.post("/api/req/venues/recommend", json={"description": "valid text here", "attendees": "many"})
    assert r.json()["fields"]["attendees"] == "The number of participants must be a valid number."
    r = c.post("/api/auth/login", json={"email": "", "password": ""})
    assert "email address" in r.json()["detail"] or "email address" in " ".join(r.json()["messages"])
    for bad in (r.text,):
        for jargon in ("String should", "Field required", "Unprocessable", "loc", "type_error", "pydantic", "ctx"):
            assert jargon not in bad


def test_server_errors_hide_internals_but_are_logged(app, actors, monkeypatch, caplog):
    c = client(app, raise_exc=False); c.post("/api/auth/login", json={"email": "u2024405@giki.edu.pk", "password": PASSWORD})
    from app.services import courses
    monkeypatch.setattr(courses, "list_courses", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("psycopg2 OperationalError: password=hunter2 host=db")))
    with caplog.at_level("ERROR"):
        r = c.get("/api/courses")
    assert r.status_code == 500 and r.json()["detail"] == "Something went wrong while processing your request. Please try again later."
    assert "hunter2" not in r.text and "psycopg2" not in r.text and "Traceback" not in r.text
    assert any("hunter2" in rec.getMessage() or (rec.exc_info and "hunter2" in str(rec.exc_info[1])) for rec in caplog.records)      # detail preserved server-side
    assert c.get("/api/nope").json()["detail"] == "We couldn't find what you were looking for."
    assert c.delete("/api/auth/me").json()["detail"] == "That action isn't supported."
