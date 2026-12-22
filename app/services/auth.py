"""Authentication: scrypt password hashing, server-side revocable sessions, lockout, provisioning (random temporary passwords)."""
import hashlib
import datetime as dt
import hmac
import re
import secrets
from datetime import datetime, timedelta

from app import config, db
from . import audit
from .actor import Actor, SCOPES
from .errors import Forbidden, NotFound, Unauthenticated, ValidationFailed, Conflict, RuleViolation

_SCRYPT = dict(n=2 ** 14, r=8, p=1, dklen=32)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        scheme, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), **_SCRYPT)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except Exception:
        return False


def validate_password_strength(password: str) -> None:
    if len(password) < 8 or not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValidationFailed("Your password must be at least 8 characters long and include both letters and numbers.")


def parse_dob(value) -> datetime.date:
    try:
        d = value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value).strip())
    except (ValueError, TypeError):
        raise ValidationFailed("Please enter the date of birth as a valid date (YYYY-MM-DD).")
    if d >= dt.date.today() or d.year < 1930:
        raise ValidationFailed("Please enter a realistic date of birth.")
    return d


# Temporary initial passwords (owner decision 2026-12-10): random for every student and faculty account, never derived from personal data
# (CNIC, date of birth, registration number). Ambiguous characters (0/O, 1/l/I) are left out so a password read from the screen can be typed.
_TEMP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"
TEMP_LENGTH = 12


def generate_initial_password() -> str:
    while True:
        pw = "".join(secrets.choice(_TEMP_ALPHABET) for _ in range(TEMP_LENGTH))
        if re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw):
            return pw


def initial_password_for(role: str, date_of_birth=None) -> str | None:
    """Bootstrap credential for administrator accounts only (ADMIN_INITIAL_PASSWORD, changed at first sign-in).
    Students and faculty receive a random password from generate_initial_password() instead."""
    return (config.ADMIN_INITIAL_PASSWORD or None) if role == "admin" else None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _load_scopes(cur, user_id: str) -> frozenset:
    cur.execute("SELECT scope FROM admin_scopes WHERE user_id=%s", (user_id,))
    return frozenset(r["scope"] for r in cur.fetchall())


def login(email: str, password: str, user_agent: str = "") -> tuple[str, Actor, bool]:
    """Verify credentials and open a session. Returns (token, actor, must_change_password).

    The role is read from the database record - never from anything the client sends.
    Error messages are deliberately identical for unknown user / wrong password.
    """
    generic = Unauthenticated("Invalid email or password.")
    email = (email or "").strip().lower()
    if not email or not password:
        raise generic
    with db.tx() as cur:
        cur.execute("SELECT * FROM users WHERE lower(email) = %s FOR UPDATE", (email,))
        user = cur.fetchone()
        if not user:
            hash_password(password)  # equalise timing
            audit.log_independent(None, "auth.login", "user", email, "failed", {"reason": "unknown email"})
            raise generic
        if user["locked_until"] and user["locked_until"] > datetime.now():
            audit.log_independent(None, "auth.login", "user", user["user_id"], "denied", {"reason": "locked"})
            raise Unauthenticated("Account temporarily locked after repeated failed sign-ins. Try again later.")
        if not user["is_active"] or not user["password_hash"] or not verify_password(password, user["password_hash"]):
            fails = user["failed_logins"] + 1
            locked = datetime.now() + timedelta(minutes=config.LOCKOUT_MINUTES) if fails >= config.MAX_FAILED_LOGINS else None
            cur.execute("UPDATE users SET failed_logins=%s, locked_until=%s WHERE user_id=%s",
                        (0 if locked else fails, locked, user["user_id"]))
            audit.log(cur, None, "auth.login", "user", user["user_id"], "failed", {"reason": "bad credentials or inactive"})
            # commit the failure counters even though we raise
            cur.connection.commit()
            raise generic
        cur.execute("UPDATE users SET failed_logins=0, locked_until=NULL WHERE user_id=%s", (user["user_id"],))
        token = secrets.token_urlsafe(32)
        cur.execute("INSERT INTO auth_sessions (token_hash, user_id, expires_at, user_agent) VALUES (%s,%s,%s,%s)",
                    (_hash_token(token), user["user_id"], datetime.now() + timedelta(hours=config.SESSION_TTL_HOURS), user_agent[:200]))
        actor = Actor(user["user_id"], user["role"], _load_scopes(cur, user["user_id"]), "web", user["full_name"], bool(user["must_change_password"]))
        audit.log(cur, actor, "auth.login", "user", user["user_id"], "success", {"must_change_password": bool(user["must_change_password"])})
        return token, actor, user["must_change_password"]


def authenticate(token: str | None) -> Actor:
    if not token:
        raise Unauthenticated("Sign in required.")
    row = db.query_one(
        """SELECT u.user_id, u.role, u.full_name, u.is_active, u.must_change_password,
                  CASE WHEN u.role='admin'
                       THEN COALESCE(ARRAY(SELECT sc.scope FROM admin_scopes sc WHERE sc.user_id = u.user_id), '{}')
                       ELSE '{}'::text[] END AS scopes
             FROM auth_sessions s JOIN users u USING (user_id)
            WHERE s.token_hash=%s AND NOT s.revoked AND s.expires_at > now()""",
        (_hash_token(token),),
    )
    if not row or not row["is_active"]:
        raise Unauthenticated("Session expired. Please sign in again.")
    return Actor(row["user_id"], row["role"], frozenset(row["scopes"] or ()), "web", row["full_name"], bool(row["must_change_password"]))


def logout(token: str | None, actor: Actor | None = None) -> None:
    if token:
        with db.tx() as cur:
            cur.execute("UPDATE auth_sessions SET revoked=TRUE WHERE token_hash=%s", (_hash_token(token),))
            if actor:
                audit.log(cur, actor, "auth.logout", "user", actor.user_id)


def _new_session(cur, user_id: str, user_agent: str = "") -> str:
    token = secrets.token_urlsafe(32)
    cur.execute("INSERT INTO auth_sessions (token_hash, user_id, expires_at, user_agent) VALUES (%s,%s,%s,%s)",
                (_hash_token(token), user_id, dt.datetime.now() + dt.timedelta(hours=config.SESSION_TTL_HOURS), user_agent[:200]))
    return token


def change_password(actor: Actor, current: str, new: str, confirm: str | None = None, user_agent: str = "") -> str:
    """Change the caller's password. All older sessions are revoked and a fresh session token is returned (session rotation)."""
    if confirm is not None and confirm != new:
        raise ValidationFailed("The new password and its confirmation do not match.")
    validate_password_strength(new)
    with db.tx() as cur:
        cur.execute("SELECT password_hash, role, date_of_birth FROM users WHERE user_id=%s FOR UPDATE", (actor.user_id,))
        u = cur.fetchone()
        if not verify_password(current, u["password_hash"]):
            audit.log_independent(actor, "auth.change_password", "user", actor.user_id, "failed", {"reason": "bad current password"})
            raise Forbidden("Your current password is not correct.")
        if hmac.compare_digest(current, new):                     # the temporary password is the current one, so it cannot be kept
            raise ValidationFailed("Your new password must be different from your current password.")
        if u["role"] == "admin" and config.ADMIN_INITIAL_PASSWORD and hmac.compare_digest(new, config.ADMIN_INITIAL_PASSWORD):
            raise ValidationFailed("Please choose a personal password; the temporary default password cannot be reused.")
        cur.execute("UPDATE users SET password_hash=%s, must_change_password=FALSE, failed_logins=0, locked_until=NULL WHERE user_id=%s", (hash_password(new), actor.user_id))
        cur.execute("UPDATE auth_sessions SET revoked=TRUE WHERE user_id=%s", (actor.user_id,))
        token = _new_session(cur, actor.user_id, user_agent)
        audit.log(cur, actor, "auth.change_password", "user", actor.user_id)          # never records any password material
        return token


# ── Provisioning (CLI + admin portal) ───────────────────────

def create_user(actor: Actor | None, *, user_id: str, full_name: str, email: str, role: str,
                password: str | None = None, scopes: list[str] | None = None, must_change: bool = True,
                date_of_birth=None, deposit_received: bool = False, use_initial_password: bool = False) -> dict:
    if actor is not None:
        actor.require_scope("super")
    if role not in ("student", "faculty", "admin"):
        raise ValidationFailed("Role must be student, faculty or admin.")
    if not re.fullmatch(r"[A-Za-z0-9]{3,10}", user_id or ""):
        raise ValidationFailed("User ID must be 3-10 letters/digits.")
    if not EMAIL_RE.match(email or ""):
        raise ValidationFailed("A valid email address is required.")
    if not (full_name or "").strip():
        raise ValidationFailed("Full name is required.")
    scopes = scopes or []
    if any(s not in SCOPES for s in scopes):
        raise ValidationFailed(f"Scopes must be among {', '.join(SCOPES)}.")
    if role == "admin" and not scopes:
        raise ValidationFailed("Administrators need at least one scope.")
    dob = parse_dob(date_of_birth) if date_of_birth else None
    generated = None
    if password:
        validate_password_strength(password)
    elif use_initial_password:
        if role == "admin":
            password = initial_password_for(role)
        else:
            password = generated = generate_initial_password()   # shown once to the provisioning administrator, stored only as a hash
        must_change = True
    with db.tx() as cur:
        cur.execute("SELECT 1 FROM users WHERE user_id=%s OR lower(email)=lower(%s)", (user_id, email))
        if cur.fetchone():
            raise Conflict("A user with that ID or email already exists.")
        cur.execute(
            "INSERT INTO users (user_id, full_name, role, email, password_hash, must_change_password, date_of_birth) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (user_id, full_name.strip(), role, email.strip().lower(), hash_password(password) if password else None, must_change, dob))
        if role == "student":
            cur.execute("INSERT INTO student_profiles (user_id) VALUES (%s)", (user_id,))
            from . import billing
            billing.init_student_deposit(cur, user_id, paid=deposit_received, recorded_by=getattr(actor, "user_id", None))
        for s in scopes if role == "admin" else []:
            cur.execute("INSERT INTO admin_scopes (user_id, scope) VALUES (%s,%s)", (user_id, s))
        audit.log(cur, actor, "user.create", "user", user_id, detail={"role": role, "scopes": scopes, "has_dob": bool(dob)})
    out = {"user_id": user_id, "role": role, "initial_password_set": bool(password)}
    if generated:
        out["temporary_password"] = generated
    return out


def set_password(actor: Actor | None, user_id: str, password: str, must_change: bool = True) -> None:
    if actor is not None:
        actor.require_scope("super")
    validate_password_strength(password)
    with db.tx() as cur:
        cur.execute("UPDATE users SET password_hash=%s, must_change_password=%s, failed_logins=0, locked_until=NULL WHERE user_id=%s",
                    (hash_password(password), must_change, user_id))
        if cur.rowcount == 0:
            raise NotFound("User not found.")
        cur.execute("UPDATE auth_sessions SET revoked=TRUE WHERE user_id=%s", (user_id,))
        audit.log(cur, actor, "user.set_password", "user", user_id)


def update_user(actor: Actor, user_id: str, *, role: str | None = None, scopes: list[str] | None = None,
                is_active: bool | None = None, full_name: str | None = None, enrollment_status: str | None = None) -> dict:
    actor.require_scope("super")
    with db.tx() as cur:
        cur.execute("SELECT * FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
        u = cur.fetchone()
        if not u:
            raise NotFound("User not found.")
        if user_id == actor.user_id and (is_active is False or (role and role != "admin")):
            raise Forbidden("You cannot deactivate or demote your own account.")
        if role is not None:
            if role not in ("student", "faculty", "admin"):
                raise ValidationFailed("Invalid role.")
            cur.execute("UPDATE users SET role=%s WHERE user_id=%s", (role, user_id))
        eff_role = role or u["role"]
        if scopes is not None:
            if any(s not in SCOPES for s in scopes):
                raise ValidationFailed("Invalid scope.")
            cur.execute("DELETE FROM admin_scopes WHERE user_id=%s", (user_id,))
            if eff_role == "admin":
                if not scopes:
                    raise ValidationFailed("Administrators need at least one scope.")
                for s in scopes:
                    cur.execute("INSERT INTO admin_scopes (user_id, scope) VALUES (%s,%s)", (user_id, s))
        if eff_role != "admin":
            cur.execute("DELETE FROM admin_scopes WHERE user_id=%s", (user_id,))
        if is_active is not None:
            cur.execute("UPDATE users SET is_active=%s WHERE user_id=%s", (is_active, user_id))
            if not is_active:
                cur.execute("UPDATE auth_sessions SET revoked=TRUE WHERE user_id=%s", (user_id,))
        if full_name:
            cur.execute("UPDATE users SET full_name=%s WHERE user_id=%s", (full_name.strip(), user_id))
        if enrollment_status is not None and eff_role == "student":
            if enrollment_status not in ("active", "graduating", "graduated", "withdrawn"):
                raise ValidationFailed("enrollment_status must be active, graduating, graduated or withdrawn.")
            cur.execute("""INSERT INTO student_profiles (user_id, enrollment_status) VALUES (%s, %s)
                           ON CONFLICT (user_id) DO UPDATE SET enrollment_status = EXCLUDED.enrollment_status""", (user_id, enrollment_status))
        if role is not None or scopes is not None:
            cur.execute("UPDATE auth_sessions SET revoked=TRUE WHERE user_id=%s", (user_id,))  # force re-auth with new rights
        audit.log(cur, actor, "user.update", "user", user_id, detail={"role": role, "scopes": scopes, "is_active": is_active, "enrollment_status": enrollment_status})
    return get_user(actor, user_id)


def delete_user(actor: Actor, user_id: str) -> dict:
    """Permanently remove a student account (and its student-owned campus records) when the student leaves the institute."""
    actor.require_scope("super")
    with db.tx() as cur:
        cur.execute("SELECT user_id, full_name, role, email FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
        u = cur.fetchone()
        if not u:
            raise NotFound("User not found.")
        if u["role"] != "student":
            raise Forbidden("Only student accounts can be deleted here.")
        # Release any equipment held by the removed student so inventory stays consistent.
        cur.execute(
            """UPDATE lab_equipment
               SET status='available', custodian_id=NULL, checkout_date=NULL, due_date=NULL, purpose=NULL
               WHERE custodian_id=%s""",
            (user_id,),
        )
        # Remove dependent child records in FK-safe order before deleting the user row.
        cur.execute("DELETE FROM mess_challans WHERE user_id=%s OR invoice_id IN (SELECT invoice_id FROM mess_invoices WHERE user_id=%s)", (user_id, user_id))
        cur.execute("DELETE FROM mess_invoice_adjustments WHERE invoice_id IN (SELECT invoice_id FROM mess_invoices WHERE user_id=%s)", (user_id,))
        cur.execute("DELETE FROM mess_payments WHERE user_id=%s OR invoice_id IN (SELECT invoice_id FROM mess_invoices WHERE user_id=%s)", (user_id, user_id))
        cur.execute("DELETE FROM mess_invoices WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM mess_deposit_transactions WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM mess_deposit_accounts WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM mess_clearances WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM mess_qr_redemptions WHERE user_id=%s OR issuance_id IN (SELECT issuance_id FROM mess_qr_issuances WHERE user_id=%s)", (user_id, user_id))
        cur.execute("DELETE FROM mess_qr_issuances WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM mess_out_requests WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM mess_rebates WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM mess_ledger WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM gate_passes WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM enrollments WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM bookings WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM society_requisitions WHERE applicant_id=%s", (user_id,))
        cur.execute("DELETE FROM equipment_custody_log WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM no_show_records WHERE user_id=%s", (user_id,))
        cur.execute("DELETE FROM users WHERE user_id=%s", (user_id,))
        audit.log(cur, actor, "user.delete", "user", user_id, detail={"full_name": u["full_name"], "email": u["email"], "role": u["role"]})
    return {"ok": True, "user_id": user_id, "message": f"Student {u['full_name']} ({user_id}) has been deleted."}


def get_user(actor: Actor, user_id: str) -> dict:
    actor.require_scope("super")
    with db.tx() as cur:
        cur.execute("""SELECT u.user_id, u.full_name, u.role, u.email, u.is_active, u.created_at,
                              (u.password_hash IS NOT NULL) AS has_password, (u.date_of_birth IS NOT NULL) AS has_dob, u.must_change_password,
                              sp.program, sp.enrollment_status, sp.admission_batch
                         FROM users u LEFT JOIN student_profiles sp USING (user_id) WHERE u.user_id=%s""", (user_id,))
        u = cur.fetchone()
        if not u:
            raise NotFound("User not found.")
        u = dict(u); u["scopes"] = sorted(_load_scopes(cur, user_id))
        return u


def list_users(actor: Actor, role: str | None = None, q: str | None = None) -> list[dict]:
    actor.require_scope("super")
    where, params = [], []
    if role:
        where.append("u.role=%s"); params.append(role)
    if q:
        where.append("(u.user_id ILIKE %s OR u.full_name ILIKE %s OR u.email ILIKE %s)"); params += [f"%{q}%"] * 3
    return db.query(
        f"""SELECT u.user_id, u.full_name, u.role, u.email, u.is_active, (u.password_hash IS NOT NULL) AS has_password, (u.date_of_birth IS NOT NULL) AS has_dob, u.must_change_password,
                   CASE WHEN u.password_hash IS NULL THEN 'none' WHEN u.must_change_password THEN 'temporary' ELSE 'personal' END AS credential_state,
                   COALESCE(string_agg(s.scope, ',' ORDER BY s.scope), '') AS scopes,
                   MAX(sp.enrollment_status) AS enrollment_status
            FROM users u LEFT JOIN admin_scopes s USING (user_id) LEFT JOIN student_profiles sp USING (user_id)
            {('WHERE ' + ' AND '.join(where)) if where else ''} GROUP BY u.user_id ORDER BY u.role, u.user_id""", params)


def set_date_of_birth(actor: Actor | None, user_id: str, dob) -> None:
    if actor is not None:
        actor.require_scope("super")
    d = parse_dob(dob)
    with db.tx() as cur:
        cur.execute("UPDATE users SET date_of_birth=%s WHERE user_id=%s", (d, user_id))
        if cur.rowcount == 0:
            raise NotFound("User not found.")
        audit.log(cur, actor, "user.set_dob", "user", user_id)


def _issue(cur, actor: Actor | None, user_id: str, taken: set | None = None) -> dict:
    cur.execute("SELECT user_id, role, full_name, email, is_active FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
    u = cur.fetchone()
    if not u:
        raise NotFound(f"User {user_id} not found.")
    if u["role"] not in ("student", "faculty"):            # administrators are never reset by bulk/test provisioning (no accidental lock-out)
        raise ValidationFailed(f"{user_id} is an administrator; administrator passwords are set with 'Set password' or the create-admin command.")
    if actor is not None and actor.user_id == user_id:
        raise ValidationFailed("You cannot reset your own account here.")
    pw = generate_initial_password()
    while taken is not None and pw in taken:                 # every account in one batch gets a different password
        pw = generate_initial_password()
    if taken is not None:
        taken.add(pw)
    cur.execute("UPDATE users SET password_hash=%s, must_change_password=TRUE, failed_logins=0, locked_until=NULL WHERE user_id=%s", (hash_password(pw), user_id))
    cur.execute("UPDATE auth_sessions SET revoked=TRUE WHERE user_id=%s", (user_id,))
    audit.log(cur, actor, "user.reset_initial_password", "user", user_id)       # the password itself is never logged
    return {"user_id": u["user_id"], "full_name": u["full_name"], "email": u["email"], "role": u["role"], "temporary_password": pw}


def provision_initial_password(actor: Actor | None, user_id: str) -> dict:
    """Issue a new random temporary password to one student/faculty account; it is returned once and must be changed at next sign-in."""
    return provision_initial_passwords(actor, [user_id])["credentials"][0]


def provision_initial_passwords(actor: Actor | None, user_ids: list[str]) -> dict:
    """Reset several student/faculty accounts at once (all or nothing). The temporary passwords appear only in this result."""
    if actor is not None:
        actor.require_scope("super")
    ids = list(dict.fromkeys(u.strip() for u in user_ids if u and u.strip()))
    if not ids:
        raise ValidationFailed("Select at least one student or faculty account.")
    if len(ids) > 500:
        raise ValidationFailed("At most 500 accounts can be reset at once.")
    with db.tx() as cur:
        taken: set = set()
        creds = [_issue(cur, actor, uid, taken) for uid in ids]
    return {"credentials": creds, "must_change_password": True}


# ── Bulk provisioning: preview, then an explicit confirmation ──
# Credential state of an account: none (no password), temporary (an issued password not yet replaced; must_change_password) or
# personal (the user has chosen their own). "needs_provisioning" = active students/faculty in state none or temporary, so a bulk run
# never touches a password a user has chosen. Replacing personal passwords needs mode "all"/"selected" AND overwrite_personal.
PROVISION_MODES = ("needs_provisioning", "all", "selected")
_STATE_SQL = "CASE WHEN password_hash IS NULL THEN 'none' WHEN must_change_password THEN 'temporary' ELSE 'personal' END"


def _targets(cur, actor: Actor | None, mode: str, user_ids: list[str] | None, lock: bool) -> tuple[list[dict], list[dict]]:
    if mode not in PROVISION_MODES:
        raise ValidationFailed("Choose which accounts to provision.")
    cols = f"user_id, full_name, email, role, is_active, {_STATE_SQL} AS credential_state"
    tail = " ORDER BY user_id" + (" FOR UPDATE" if lock else "")
    excluded: list[dict] = []
    if mode == "selected":
        ids = list(dict.fromkeys(u.strip() for u in (user_ids or []) if u and u.strip()))
        if not ids:
            raise ValidationFailed("Select at least one student or faculty account.")
        if len(ids) > 500:
            raise ValidationFailed("At most 500 accounts can be reset at once.")
        cur.execute(f"SELECT {cols} FROM users WHERE user_id = ANY(%s){tail}", (ids,))
        found = {r["user_id"]: dict(r) for r in cur.fetchall()}
        rows = []
        for uid in ids:
            r = found.get(uid)
            if not r:
                excluded.append({"user_id": uid, "reason": "not found"})
            elif r["role"] not in ("student", "faculty"):
                excluded.append({"user_id": uid, "reason": "administrator"})
            elif actor is not None and uid == actor.user_id:
                excluded.append({"user_id": uid, "reason": "your own account"})
            else:
                rows.append(r)
        return rows, excluded
    where = "is_active AND role IN ('student','faculty')" + ("" if mode == "all" else " AND (password_hash IS NULL OR must_change_password)")
    cur.execute(f"SELECT {cols} FROM users WHERE {where}{tail}")
    return [dict(r) for r in cur.fetchall()], excluded


def _fingerprint(mode: str, rows: list[dict]) -> str:
    """Identifies exactly what the administrator saw in the preview; the run is refused if the target set has changed since."""
    return hashlib.sha256((mode + "|" + ";".join(f"{r['user_id']}:{r['credential_state']}" for r in rows)).encode()).hexdigest()[:32]


def preview_provisioning(actor: Actor | None, mode: str = "needs_provisioning", user_ids: list[str] | None = None) -> dict:
    """What a bulk provisioning run would do. Changes nothing and returns no password."""
    if actor is not None:
        actor.require_scope("super")
    with db.tx() as cur:
        rows, excluded = _targets(cur, actor, mode, user_ids, lock=False)
    counts = {k: sum(1 for r in rows if r["credential_state"] == k) for k in ("none", "temporary", "personal")}
    return {"mode": mode, "accounts": [{k: r[k] for k in ("user_id", "full_name", "email", "role", "credential_state")} for r in rows],
            "count": len(rows), "counts": counts, "overwrites_personal": counts["personal"], "excluded": excluded,
            "confirmation": _fingerprint(mode, rows)}


def run_provisioning(actor: Actor | None, mode: str, confirmation: str, user_ids: list[str] | None = None,
                     overwrite_personal: bool = False) -> dict:
    """Issue random temporary passwords to the previewed accounts (all or nothing). Refused if the accounts changed since the preview,
    if the selection contains an administrator/unknown account/the caller, or if it would replace a user-chosen password without
    overwrite_personal. The passwords exist only in this result."""
    if actor is not None:
        actor.require_scope("super")
    with db.tx() as cur:
        rows, excluded = _targets(cur, actor, mode, user_ids, lock=True)
        if excluded:
            raise ValidationFailed("These accounts cannot be reset here: " + ", ".join(f"{e['user_id']} ({e['reason']})" for e in excluded) + ".")
        if not rows:
            raise RuleViolation("No account needs a temporary password.", code="nothing_to_provision")
        if not confirmation or not hmac.compare_digest(str(confirmation), _fingerprint(mode, rows)):
            raise Conflict("The accounts have changed since the preview. Please review the preview again.", code="preview_stale")
        personal = sum(1 for r in rows if r["credential_state"] == "personal")
        if personal and not overwrite_personal:
            raise RuleViolation(f"{personal} account(s) already use a password chosen by their owner. Confirm explicitly to replace them.",
                                code="confirm_overwrite", details={"personal": personal})
        taken: set = set()
        creds = [_issue(cur, actor, r["user_id"], taken) for r in rows]
        audit.log(cur, actor, "user.provision_bulk", "user", None, detail={"mode": mode, "accounts": len(creds), "replaced_personal": personal,
                                                                        "user_ids": [c["user_id"] for c in creds][:500]})
    return {"credentials": creds, "count": len(creds), "replaced_personal": personal, "must_change_password": True}
