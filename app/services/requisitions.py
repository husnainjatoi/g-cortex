"""Requisition Management: venues, multi-tier society requisitions, and the natural-language venue recommender."""
import datetime
import json
import re

from app import db
from . import audit, clock, events, settings
from .actor import Actor
from .audit import op
from .errors import Conflict, Forbidden, NotFound, RuleViolation, ValidationFailed

REQUISITION_SUBMITTED = "requisition.submitted"
REQUISITION_ADVANCED = "requisition.advanced"
REQUISITION_APPROVED = "requisition.approved"
REQUISITION_REJECTED = "requisition.rejected"
REQUISITION_CANCELLED = "requisition.cancelled"
VENUE_BOOKED = "venue.booked"
VENUE_RELEASED = "venue.released"

TERMINAL = ("approved", "rejected", "cancelled")
VENUE_ID_RE = re.compile(r"^[A-Z0-9_]{3,20}$")


# ── Venues ──────────────────────────────────────────────────

def list_venues(actor: Actor, category: str | None = None, q: str | None = None, include_inactive: bool = False) -> list[dict]:
    if include_inactive:
        actor.require_scope("requisition")
    where, params = [], []
    if not include_inactive:
        where.append("is_active")
    if category:
        where.append("category=%s"); params.append(category)
    if q:
        where.append("(name ILIKE %s OR COALESCE(facilities,'') ILIKE %s OR COALESCE(description,'') ILIKE %s)"); params += [f"%{q}%"] * 3
    return db.query(f"SELECT * FROM venues {('WHERE ' + ' AND '.join(where)) if where else ''} ORDER BY category, venue_id", params)


def get_venue(actor: Actor, venue_id: str) -> dict:
    v = db.query_one("SELECT * FROM venues WHERE venue_id=%s AND is_active", ((venue_id or "").upper().strip(),))
    if not v:
        raise NotFound("That venue does not exist or is no longer available.")
    return v


def venue_availability(actor: Actor, venue_id: str, date: str) -> dict:
    d = clock.parse_date(date, "date")
    v = db.query_one("SELECT * FROM venues WHERE venue_id=%s", ((venue_id or "").upper(),))
    if not v:
        raise NotFound("Venue not found.")
    rows = db.query("""SELECT booking_code, start_ts, end_ts, status, source FROM bookings WHERE venue_id=%s AND status IN ('approved','pending','checked_in')
                       AND start_ts::date = %s ORDER BY start_ts""", (v["venue_id"], d))
    return {"venue": v["name"], "venue_id": v["venue_id"], "date": str(d), "busy": [
        {"from": r["start_ts"].strftime("%H:%M"), "to": r["end_ts"].strftime("%H:%M"), "status": r["status"]} for r in rows]}


VENUE_EXTRA = ("building", "wheelchair_accessible", "accessibility_notes", "equipment", "event_types", "restrictions", "open_from", "open_until")


def _clean_extra(f: dict) -> dict:
    out = {}
    for k in VENUE_EXTRA:
        if k in f and f[k] is not None:
            v = f[k]
            if k in ("open_from", "open_until"):
                v = clock.parse_time(v, "opening time" if k == "open_from" else "closing time").strftime("%H:%M") if str(v).strip() else None
            elif k == "wheelchair_accessible":
                v = bool(v)
            else:
                v = str(v).strip()[:500] or None
            out[k] = v
    if out.get("open_from") and out.get("open_until") and out["open_from"] >= out["open_until"]:
        raise ValidationFailed("The venue must open before it closes.")
    return out


@op("venue.create", "venue", "venue_id")
def create_venue(actor: Actor, venue_id: str, name: str, capacity: int, category: str, facilities: str = "", description: str = "",
                 requires_approval: bool = True, exclusive: bool = True, **extra) -> dict:
    actor.require_scope("requisition")
    vid = (venue_id or "").upper().strip()
    if not VENUE_ID_RE.match(vid):
        raise ValidationFailed("Venue ID must be 3-20 characters: A-Z, 0-9, underscore.")
    _validate_venue(name, capacity, category)
    with db.tx() as cur:
        cur.execute("SELECT 1 FROM venues WHERE venue_id=%s", (vid,))
        if cur.fetchone():
            raise Conflict(f"Venue {vid} already exists.")
        x = {**_clean_extra(extra), "data_source": "admin"}
        cur.execute(f"""INSERT INTO venues (venue_id, name, capacity, requires_approval, category, facilities, description, exclusive, {', '.join(x)})
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s{', %s' * len(x)})""",
                    (vid, name.strip(), int(capacity), requires_approval, category.strip().lower(), facilities, description, exclusive, *x.values()))
        audit.log(cur, actor, "venue.create", "venue", vid, detail={"name": name, "capacity": capacity, "category": category})
    return db.query_one("SELECT * FROM venues WHERE venue_id=%s", (vid,))


def _validate_venue(name, capacity, category):
    if not (name or "").strip() or len(name) > 100:
        raise ValidationFailed("Venue name is required (max 100 characters).")
    try:
        if int(capacity) < 1 or int(capacity) > 5000:
            raise ValueError
    except (TypeError, ValueError):
        raise ValidationFailed("Capacity must be between 1 and 5000.")
    if not (category or "").strip():
        raise ValidationFailed("Category is required.")


@op("venue.update", "venue", "venue_id")
def update_venue(actor: Actor, venue_id: str, **fields) -> dict:
    actor.require_scope("requisition")
    allowed = {"name", "capacity", "category", "facilities", "description", "requires_approval", "is_active", "exclusive"}
    f = {k: v for k, v in fields.items() if k in allowed and v is not None}
    f.update(_clean_extra(fields))
    if not f:
        raise ValidationFailed("Nothing to update.")
    with db.tx() as cur:
        cur.execute("SELECT * FROM venues WHERE venue_id=%s FOR UPDATE", ((venue_id or "").upper(),))
        v = cur.fetchone()
        if not v:
            raise NotFound("Venue not found.")
        _validate_venue(f.get("name", v["name"]), f.get("capacity", v["capacity"]), f.get("category", v["category"]))
        cur.execute(f"UPDATE venues SET {','.join(k + '=%s' for k in f)}, data_source='admin' WHERE venue_id=%s", [*f.values(), v["venue_id"]])
        audit.log(cur, actor, "venue.update", "venue", v["venue_id"], detail={k: str(val) for k, val in f.items()})
    return db.query_one("SELECT * FROM venues WHERE venue_id=%s", (v["venue_id"],))


# ── Natural-language venue recommender ──────────────────────
# Data-driven: every venue declares the event types it suits, its facilities/equipment, accessibility and opening hours, so new venues
# are recommended without code changes.

EVENT_KEYWORDS = {
    "hackathon": ("hackathon", "coding", "programming contest", "code jam", "ctf", "game jam"),
    "workshop": ("workshop", "training", "bootcamp", "hands-on", "tutorial session", "masterclass"),
    "lab": ("lab session", "hardware", "circuit", "fpga", "robotics", "embedded", "arduino", "soldering"),
    "conference": ("conference", "summit", "convention", "symposium"),
    "seminar": ("seminar", "guest lecture", "talk", "keynote", "panel", "webinar", "speaker", "lecture series"),
    "lecture": ("lecture", "class", "makeup class", "tutorial", "review session"),
    "meeting": ("meeting", "cabinet", "committee", "interview", "boardroom", "briefing", "planning session"),
    "debate": ("debate", "declamation", "model united nations", "mun", "quiz", "elocution", "spelling bee"),
    "cultural": ("cultural", "concert", "music", "fest", "festival", "performance", "drama", "play", "qawwali", "musical", "talent show", "fashion show"),
    "ceremony": ("ceremony", "convocation", "award", "orientation", "farewell", "welcome", "inauguration", "graduation"),
    "social": ("dinner", "reception", "social", "party", "iftar", "gathering", "alumni", "tea", "lunch", "get-together", "meetup",
               "farewell dinner", "farewell party", "welcome dinner", "welcome party"),
    "exhibition": ("exhibition", "expo", "showcase", "poster", "demo day", "fair", "career fair", "stall"),
    "screening": ("screening", "movie", "film", "match screening"),
    "study": ("study", "revision", "group study", "group work", "discussion"),
}
RELATED = {"seminar": {"lecture", "conference", "workshop"}, "lecture": {"seminar", "workshop"}, "conference": {"seminar", "ceremony"},
           "workshop": {"seminar", "lab", "hackathon"}, "hackathon": {"workshop", "lab"}, "lab": {"workshop", "hackathon"},
           "debate": {"seminar", "lecture"}, "ceremony": {"conference", "cultural"}, "cultural": {"ceremony", "social"},
           "social": {"cultural"}, "exhibition": {"social", "cultural"}, "screening": {"social", "lecture"}, "meeting": {"study"}, "study": {"meeting"}}
# what people ask for -> the words venues use for it
FACILITY_SYNONYMS = {
    "projector": ("projector", "dual_projectors", "smart_board", "presentation_display"), "screen": ("projector", "presentation_display", "smart_board", "television"),
    "microphone": ("microphones", "wireless_microphones", "podium_mic"), "mic": ("microphones", "wireless_microphones", "podium_mic"),
    "sound": ("sound_system", "dolby_sound"), "speakers": ("sound_system", "dolby_sound"), "stage": ("stage", "large_stage"),
    "ac": ("air_conditioning",), "air conditioning": ("air_conditioning",), "video conferencing": ("video_conferencing",), "zoom": ("video_conferencing",),
    "computers": ("computers", "workstations", "high_spec_workstations"), "pcs": ("computers", "workstations"), "wifi": ("wifi", "lan"), "internet": ("wifi", "lan"),
    "whiteboard": ("whiteboard", "smart_board"), "smart board": ("smart_board",), "recording": ("lecture_recorder", "tracking_camera"),
    "lighting": ("stage_lighting",), "catering": ("catering", "dining_room"), "tv": ("television",), "seating": ("tiered_seating", "flexible_seating", "lounge_seating"),
}
_ACCESS = re.compile(r"wheelchair|accessible|accessibility|disab|step-free|mobility", re.I)


def _tokens(v: dict) -> set[str]:
    return {x.strip().lower() for x in f"{v.get('facilities') or ''},{v.get('equipment') or ''}".split(",") if x.strip()}


def _wanted(facilities: str, desc: str) -> list[str]:
    wants = [f.strip().lower().replace("_", " ") for f in re.split(r"[,;]", facilities or "") if f.strip()]
    for kw in FACILITY_SYNONYMS:
        if re.search(r"\b" + re.escape(kw) + r"\b", desc) and kw not in wants:
            wants.append(kw)
    return wants


def _has(want: str, have: set[str]) -> str | None:
    names = FACILITY_SYNONYMS.get(want, ()) + (want.replace(" ", "_"),)
    return next((h for h in sorted(have) if any(n == h or n in h for n in names)), None)


def detect_event_type(desc: str) -> str | None:
    best = None
    for et, kws in EVENT_KEYWORDS.items():
        hits = [k for k in kws if re.search(r"\b" + re.escape(k) + r"\b", desc)]
        if hits and (best is None or max(map(len, hits)) > best[1]):
            best = (et, max(map(len, hits)))
    return best[0] if best else None


def _open(v: dict, start: datetime.datetime, end: datetime.datetime) -> bool:
    if not (v.get("open_from") and v.get("open_until")):
        return True
    return end.date() == start.date() and v["open_from"] <= start.time() and end.time() <= v["open_until"]


def _next_free(cur, v: dict, start: datetime.datetime, hours: float) -> str | None:
    """The first start time on the same day (from the requested time on, then earlier) when the venue is open and not booked."""
    day = start.date()
    lo = datetime.datetime.combine(day, v.get("open_from") or datetime.time(8, 0))
    hi = datetime.datetime.combine(day, v.get("open_until") or datetime.time(22, 0))
    dur = datetime.timedelta(hours=hours)
    cands, t = [], lo
    while t + dur <= hi:
        cands.append(t); t += datetime.timedelta(minutes=30)
    cands.sort(key=lambda c: (c < start, abs((c - start).total_seconds())))
    for c in cands:
        cur.execute("""SELECT 1 FROM bookings WHERE venue_id=%s AND status IN ('approved','pending','checked_in') AND start_ts IS NOT NULL AND end_ts IS NOT NULL AND tsrange(start_ts,end_ts) && tsrange(%s,%s)""",
                    (v["venue_id"], c, c + dur))
        if not cur.fetchone():
            return c.strftime("%H:%M")
    return None


def recommend_venue(actor: Actor, description: str, attendees: int, facilities: str = "", date: str | None = None,
                    start_time: str | None = None, duration_hours: float = 2.0, venue_type: str = "") -> dict:
    if len((description or "").strip()) < 3:
        raise ValidationFailed("Please enter a description containing at least 3 characters.")
    try:
        attendees = int(attendees)
    except (TypeError, ValueError):
        raise ValidationFailed("Please enter the number of participants as a whole number.")
    if attendees < 1 or attendees > 10000:
        raise ValidationFailed("Please enter a number of participants between 1 and 10,000.")
    if (date and not start_time) or (start_time and not date):
        raise ValidationFailed("To check availability please enter both a date and a start time (or leave both empty).")
    try:
        hours = float(duration_hours or 2.0)
    except (TypeError, ValueError):
        raise ValidationFailed("Please enter the duration in hours.")
    if not 0.5 <= hours <= 12:
        raise ValidationFailed("The duration must be between 0.5 and 12 hours.")
    venue_type = (venue_type or "").strip().lower()
    desc = (description or "").lower()
    event = detect_event_type(desc)
    wants = _wanted(facilities, desc)
    need_access = bool(_ACCESS.search(desc) or _ACCESS.search(facilities or ""))
    wants = [w for w in wants if not _ACCESS.search(w)]
    window = None
    if date and start_time:
        s = datetime.datetime.combine(clock.parse_date(date, "date"), clock.parse_time(start_time, "start time"))
        window = (s, s + datetime.timedelta(hours=hours))
    scored, excluded = [], []
    with db.tx() as cur:
        cur.execute("SELECT * FROM venues WHERE is_active AND category <> 'sports'" + (" AND category = %s" if venue_type else "") + " ORDER BY venue_id",
                    ((venue_type,) if venue_type else ()))
        venues = [dict(r) for r in cur.fetchall()]
        for v in venues:
            cap = v["capacity"] or 0
            name = v["name"]
            if cap < attendees:
                excluded.append({"venue_id": v["venue_id"], "name": name, "reason": f"holds {cap}, you expect {attendees}"}); continue
            if need_access and v.get("wheelchair_accessible") is False:
                excluded.append({"venue_id": v["venue_id"], "name": name, "reason": "no step-free access"}); continue
            pending = 0
            if window:
                if not _open(v, *window):
                    excluded.append({"venue_id": v["venue_id"], "name": name, "reason": f"closed at that time (open {v['open_from'].strftime('%H:%M')}-{v['open_until'].strftime('%H:%M')})"})
                    continue
                cur.execute("""SELECT 1 FROM bookings WHERE venue_id=%s AND status IN ('approved','pending','checked_in') AND start_ts IS NOT NULL AND end_ts IS NOT NULL AND tsrange(start_ts,end_ts) && tsrange(%s,%s)""",
                            (v["venue_id"], *window))
                if cur.fetchone():
                    excluded.append({"venue_id": v["venue_id"], "name": name, "reason": "already booked at that time",
                                     "next_free": _next_free(cur, v, window[0], hours)}); continue
                # requests still waiting for approval do not block the venue, but the student should know
                cur.execute("""SELECT COUNT(*) AS n FROM society_requisitions WHERE venue_id=%s AND status IN ('pending_advisor_approval','pending_admin_approval')
                               AND tsrange(booking_date + start_time::time, booking_date + start_time::time + make_interval(mins => (duration_hours * 60)::int)) && tsrange(%s,%s)""",
                            (v["venue_id"], *window))
                pending = cur.fetchone()["n"]
            util = attendees / cap
            fit = 35 if util >= 0.6 else 28 if util >= 0.4 else 18 if util >= 0.25 else 8
            reasons = [f"seats {cap} for {attendees} ({round(100 * util)}% full)"]
            types = {t.strip() for t in (v.get("event_types") or "").split(",") if t.strip()}
            if event and event in types:
                suit = 30; reasons.append(f"suited to {event} events")
            elif event and types & RELATED.get(event, set()):
                suit = 15; reasons.append(f"also used for {', '.join(sorted(types & RELATED.get(event, set())))}")
            else:
                suit = 0 if event else 15
            have = _tokens(v)
            matched = {w: _has(w, have) for w in wants}
            got = sorted({m for m in matched.values() if m})
            missing = [w for w, m in matched.items() if not m]
            fac = round(25 * (len(got) / len(wants))) if wants else 10
            if got:
                reasons.append("has " + ", ".join(x.replace("_", " ") for x in got))
            if need_access and v.get("wheelchair_accessible"):
                reasons.append("step-free access")
            score = min(100, fit + suit + fac + (5 if v.get("wheelchair_accessible") else 0) - (5 * min(pending, 2)))
            if window:
                availability = "Free at the requested time" + (f" ({pending} other request{'s' if pending > 1 else ''} awaiting approval)" if pending else "")
            else:
                availability = "Choose a date and time to check availability"
            scored.append({"venue_id": v["venue_id"], "name": name, "category": v["category"], "building": v.get("building"), "description": v["description"],
                           "capacity": cap, "requires_approval": v["requires_approval"], "facilities": sorted(have), "matched_facilities": got,
                           "missing_facilities": missing, "accessible": v.get("wheelchair_accessible"), "accessibility_notes": v.get("accessibility_notes"),
                           "restrictions": v.get("restrictions"), "event_types": sorted(types),
                           "open_hours": f"{v['open_from'].strftime('%H:%M')}-{v['open_until'].strftime('%H:%M')}" if v.get("open_from") and v.get("open_until") else None,
                           "match_score": score, "reasons": reasons, "available_in_window": True if window else None, "pending_requests": pending,
                           "availability": availability, "suitability": f"{score}% match - " + "; ".join(reasons)})
    scored.sort(key=lambda x: (-x["match_score"], abs(x["capacity"] - attendees), x["venue_id"]))
    # variety: at most two suggestions from one building unless nothing else fits
    picked, per_building = [], {}
    for x in scored:
        b = x["building"] or x["venue_id"]
        if per_building.get(b, 0) < 2:
            picked.append(x); per_building[b] = per_building.get(b, 0) + 1
        if len(picked) == 5:
            break
    for x in scored:
        if len(picked) == 5:
            break
        if x not in picked:
            picked.append(x)
    picked.sort(key=lambda x: (-x["match_score"], abs(x["capacity"] - attendees), x["venue_id"]))
    busy_alt = [e for e in excluded if e.get("next_free")]
    if picked:
        guidance = f"Best match: {picked[0]['name']} ({picked[0]['match_score']}% match)."
        if picked[0]["missing_facilities"]:
            guidance += f" It does not list: {', '.join(picked[0]['missing_facilities'])}."
    else:
        guidance = "No venue matches all your requirements. Try fewer participants, a different venue type or another time."
        if busy_alt:
            guidance += f" {busy_alt[0]['name']} is free from {busy_alt[0]['next_free']} that day."
    return {"query": description, "attendees": attendees, "event_type": event, "venue_type": venue_type or None, "needs_step_free_access": need_access,
            "recommendations": picked, "excluded": excluded, "guidance": guidance}


# ── Society requisitions with multi-tier approval ───────────

def list_societies(actor: Actor) -> list[dict]:
    from . import societies
    return societies.list_societies(actor)


def my_societies(actor: Actor) -> list[dict]:
    from . import societies
    return societies.my_societies(actor)


def _stages(chain: list[dict], status: str) -> list[dict]:
    out = []
    for n in chain:
        pending_here = n["action"] == "pending" and status.startswith("pending") and (
            (n["tier"] == 1 and status == "pending_advisor_approval") or (n["tier"] == 2 and status == "pending_admin_approval"))
        out.append({**n, "label": "Faculty Advisor" if n["tier"] == 1 else "Directorate of Student Affairs",
                    "state": "current" if pending_here else n["action"]})
    return out


def _fmt(r: dict) -> dict:
    chain = json.loads(r["approval_chain"]) if r.get("approval_chain") else []
    stages = _stages(chain, r["status"])
    cur_stage = next((s for s in stages if s["state"] == "current"), None)
    out = {k: v for k, v in r.items() if k != "approval_chain"}
    out["stages"] = stages
    out["pending_authority"] = (cur_stage.get("advisor_name") or "Directorate of Student Affairs") if cur_stage else None
    return out


@op("requisition.submit", "requisition", None)
def submit_requisition(actor: Actor, venue_id: str, event_title: str, booking_date: str, start_time: str, duration_hours: float, expected_attendees: int,
                       justification: str = "", reservation_type: str = "society", society_id: int | None = None, society_name: str | None = None,
                       description: str = "", dry_run: bool = False) -> dict:
    """One reservation service for individuals AND societies, used by the web form and the assistant alike.

    * individual: submitted under the student's own account; goes to Student Affairs for approval.
    * society: on behalf of a society; the requester must be a recorded member/office-bearer when membership data exists. Without membership data
      the request is NOT auto-trusted: it is flagged `authority_verified = false` and an administrator must confirm it. If the society has a faculty
      advisor the advisor is the first approver, then Student Affairs.
    Both types share the same venue, capacity, notice, overlap and open-request-quota checks.
    """
    actor.require_role("student")
    reservation_type = (reservation_type or "").lower().strip()
    if reservation_type not in ("individual", "society"):
        raise ValidationFailed("Please choose whether this is an individual or a society reservation.")
    d, t = clock.parse_date(booking_date, "Event date"), clock.parse_time(start_time, "Start time")
    try:
        dur, att = float(duration_hours), int(expected_attendees)
    except (TypeError, ValueError):
        raise ValidationFailed("Please enter the duration and the number of participants as numbers.")
    if not (event_title or "").strip() or len(event_title) > 150:
        raise ValidationFailed("Please enter an event title (up to 150 characters).")
    if att < 1:
        raise ValidationFailed("Please enter at least 1 expected participant.")
    with db.tx() as cur:
        max_h, notice, max_open = (settings.get(cur, k) for k in ("requisition_max_hours", "requisition_notice_days", "requisition_max_pending"))
        if not 0.5 <= dur <= max_h:
            raise ValidationFailed(f"The duration must be between 0.5 and {max_h} hours.")
        if d < clock.today() + datetime.timedelta(days=notice):
            raise RuleViolation(f"Reservations need at least {notice} day(s) notice (earliest date {clock.today() + datetime.timedelta(days=notice)}).")
        start_dt = datetime.datetime.combine(d, t)
        end_dt = start_dt + datetime.timedelta(hours=dur)
        if end_dt.date() != d or t < datetime.time(7, 0):
            raise ValidationFailed("Events must start after 07:00 and end before midnight.")
        soc, authority_verified, advisor_id, advisor_name = None, True, None, None
        if reservation_type == "society":
            from . import societies
            soc = societies.resolve(cur, society_id, society_name)
            if soc["status"] != "active":
                raise RuleViolation(f"{soc['name']} is not an active society, so it cannot be used for a reservation.")
            cur.execute("SELECT COUNT(*) AS n, COUNT(*) FILTER (WHERE user_id=%s) AS me FROM society_memberships WHERE society_id=%s", (actor.user_id, soc["society_id"]))
            m = cur.fetchone()
            if m["n"] > 0 and m["me"] == 0:
                raise Forbidden(f"You are not recorded as a member or representative of {soc['name']}, so you cannot reserve a venue on its behalf.")
            authority_verified = m["n"] > 0
            advisor_id = soc["advisor_id"]
            if advisor_id:
                cur.execute("SELECT full_name FROM users WHERE user_id=%s", (advisor_id,))
                advisor_name = (cur.fetchone() or {}).get("full_name")
        cur.execute("SELECT * FROM venues WHERE venue_id=%s", ((venue_id or "").upper(),))
        v = cur.fetchone()
        if not v or not v["is_active"]:
            raise NotFound("That venue does not exist or is not available.")
        if v["category"] == "sports":
            raise RuleViolation("Sports facilities are reserved through Sports Booking, not venue reservations.")
        if att > v["capacity"]:
            raise RuleViolation(f"{v['name']} holds at most {v['capacity']} people; {att} were requested.", code="capacity_exceeded")
        if v.get("open_from") and v.get("open_until") and not (v["open_from"] <= t and end_dt.time() <= v["open_until"] and end_dt.date() == d):
            raise RuleViolation(f"{v['name']} is open {v['open_from'].strftime('%H:%M')}-{v['open_until'].strftime('%H:%M')}; please choose a time within those hours.",
                                code="venue_closed")
        cur.execute("SELECT COUNT(*) AS n FROM society_requisitions WHERE applicant_id=%s AND status IN ('pending_advisor_approval','pending_admin_approval')", (actor.user_id,))
        if cur.fetchone()["n"] >= max_open:
            raise RuleViolation(f"You already have {max_open} reservations awaiting approval. Please wait for a decision before submitting more.")
        cur.execute("""SELECT 1 FROM bookings WHERE venue_id=%s AND status IN ('approved','pending','checked_in')
                       AND start_ts IS NOT NULL AND end_ts IS NOT NULL AND tsrange(start_ts,end_ts) && tsrange(%s,%s)""", (v["venue_id"], start_dt, end_dt))
        if cur.fetchone():
            raise RuleViolation(f"{v['name']} is already reserved during {t.strftime('%H:%M')}-{end_dt.strftime('%H:%M')} on {d}.", code="venue_conflict")
        first_approver = advisor_name if (soc and advisor_id) else "Directorate of Student Affairs"
        if dry_run:
            return {"ok": True, "dry_run": True, "reservation_type": reservation_type, "society": soc["name"] if soc else None, "venue": v["name"], "date": str(d),
                    "start_time": t.strftime("%H:%M"), "end_time": end_dt.strftime("%H:%M"), "attendees": att, "first_approver": first_approver, "authority_verified": authority_verified}
        cur.execute("SELECT nextval('requisition_seq') AS n")
        rid = f"REQ-{d.year}-{cur.fetchone()['n']}"
        chain = []
        if soc and advisor_id:
            chain.append({"tier": 1, "role": "faculty_advisor", "assigned_to": advisor_id, "advisor_name": advisor_name, "action": "pending", "timestamp": None, "comments": None})
        chain.append({"tier": 2, "role": "student_affairs_admin", "assigned_to": None, "advisor_name": None, "action": "pending", "timestamp": None, "comments": None,
                      **({"note": "Requester authority for this society could not be verified from membership records - administrator must confirm."} if (soc and not authority_verified) else {})})
        status, tier = ("pending_advisor_approval", 1) if chain[0]["tier"] == 1 else ("pending_admin_approval", 2)
        cur.execute("""INSERT INTO society_requisitions (requisition_id, society_name, society_id, reservation_type, authority_verified, venue_id, applicant_id, event_title, booking_date, start_time,
                       duration_hours, expected_attendees, justification, description, current_tier, status, approval_chain)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (rid, soc["name"] if soc else None, soc["society_id"] if soc else None, reservation_type, authority_verified, v["venue_id"], actor.user_id, event_title.strip(), d,
                     t.strftime("%H:%M"), dur, att, justification, description or None, tier, status, json.dumps(chain)))
        audit.log(cur, actor, "requisition.submit", "requisition", rid, detail={"venue": v["venue_id"], "date": str(d), "type": reservation_type, "society": soc["name"] if soc else None,
                                                                              "authority_verified": authority_verified})
        events.emit(cur, REQUISITION_SUBMITTED, {"requisition_id": rid, "applicant_id": actor.user_id, "advisor_id": advisor_id if (soc and advisor_id) else None,
                                                 "event_title": event_title.strip(), "venue": v["name"], "reservation_type": reservation_type})
    return {"ok": True, "requisition_id": rid, "status": status, "reservation_type": reservation_type, "next_approver": first_approver, "authority_verified": authority_verified,
            "message": f"Reservation request {rid} submitted for {v['name']} ({'society: ' + soc['name'] if soc else 'individual'}). It is now waiting for approval by {first_approver}; the venue is not confirmed until it is approved."}


def _load_req(cur, rid: str, lock: bool = False) -> dict:
    cur.execute("""SELECT r.*, v.name AS venue_name, u.full_name AS applicant_name, COALESCE(s.name, r.society_name) AS society_display FROM society_requisitions r
                   JOIN venues v USING (venue_id) JOIN users u ON u.user_id = r.applicant_id LEFT JOIN societies s ON s.society_id = r.society_id WHERE r.requisition_id=%s""" + (" FOR UPDATE OF r" if lock else ""),
                ((rid or "").upper().strip(),))
    row = cur.fetchone()
    if not row:
        raise NotFound(f"Requisition '{rid}' not found.")
    return dict(row)


def _can_view(actor: Actor, r: dict, chain: list[dict]) -> bool:
    return (actor.user_id == r["applicant_id"] or actor.has_scope("requisition")
            or (actor.is_faculty and chain and chain[0]["tier"] == 1 and chain[0].get("assigned_to") == actor.user_id))


def get_requisition(actor: Actor, requisition_id: str) -> dict:
    with db.tx() as cur:
        r = _load_req(cur, requisition_id)
        chain = json.loads(r["approval_chain"] or "[]")
        if not _can_view(actor, r, chain):
            raise Forbidden("You do not have access to this requisition.")
        return _fmt(r)


def list_requisitions(actor: Actor, scope: str = "mine", status: str | None = None) -> list[dict]:
    """scope: 'mine' (applicant), 'assigned' (faculty advisor queue), 'all' (admin)."""
    where, params = [], []
    if scope == "all":
        actor.require_scope("requisition")
    elif scope == "assigned":
        if not actor.is_faculty and not actor.has_scope("requisition"):
            raise Forbidden("Only faculty advisors can view the advisor queue.")
        if not actor.has_scope("requisition"):
            where.append("(r.approval_chain::jsonb -> 0 ->> 'tier') = '1' AND (r.approval_chain::jsonb -> 0 ->> 'assigned_to') = %s"); params.append(actor.user_id)
    else:
        where.append("r.applicant_id=%s"); params.append(actor.user_id)
    if status:
        where.append("r.status=%s"); params.append(status)
    rows = db.query(f"""SELECT r.*, v.name AS venue_name, u.full_name AS applicant_name, COALESCE(s.name, r.society_name) AS society_display FROM society_requisitions r JOIN venues v USING (venue_id)
                        JOIN users u ON u.user_id=r.applicant_id LEFT JOIN societies s ON s.society_id=r.society_id {('WHERE ' + ' AND '.join(where)) if where else ''}
                        ORDER BY r.created_at DESC LIMIT 300""", params)
    return [_fmt(r) for r in rows]


@op("requisition.review", "requisition", "requisition_id")
def review_requisition(actor: Actor, requisition_id: str, action: str, comments: str = "") -> dict:
    action = (action or "").lower().strip()
    if action not in ("approve", "reject"):
        raise ValidationFailed("Action must be 'approve' or 'reject'.")
    comments = (comments or "").strip()
    if action == "reject" and not comments:
        raise ValidationFailed("A reason is required when rejecting a requisition.")
    with db.tx() as cur:
        r = _load_req(cur, requisition_id, lock=True)
        rid = r["requisition_id"]
        chain = json.loads(r["approval_chain"] or "[]")
        if r["status"] in TERMINAL:
            raise RuleViolation(f"Requisition {rid} is already {r['status']}.")
        tier = 1 if r["status"] == "pending_advisor_approval" else 2
        node = next(n for n in chain if n["tier"] == tier)
        if tier == 1:
            if not ((actor.is_faculty and node["assigned_to"] == actor.user_id) or actor.has_scope("requisition")):
                raise Forbidden("Tier 1 review is restricted to the society's Faculty Advisor (or a Student Affairs administrator).")
        else:
            actor.require_scope("requisition")
        node.update(action="approved" if action == "approve" else "rejected", reviewer_id=actor.user_id,
                    timestamp=clock.now().isoformat(), comments=comments or None)
        if action == "reject":
            new_status = "rejected"
        elif tier == 1:
            new_status = "pending_admin_approval"
        else:
            new_status = "approved"
            start_dt = datetime.datetime.combine(r["booking_date"], clock.parse_time(r["start_time"]))
            end_dt = start_dt + datetime.timedelta(hours=float(r["duration_hours"]))
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (r["venue_id"],))
            cur.execute("""SELECT 1 FROM bookings WHERE venue_id=%s AND status IN ('approved','checked_in') AND start_ts IS NOT NULL AND end_ts IS NOT NULL AND tsrange(start_ts,end_ts) && tsrange(%s,%s)""",
                        (r["venue_id"], start_dt, end_dt))
            if cur.fetchone():
                raise RuleViolation(f"{r['venue_name']} was booked by someone else for that slot; the requisition cannot be approved. Reject it or ask the applicant to re-apply.", code="venue_conflict")
            cur.execute("SELECT nextval('booking_seq') AS n")
            code = f"BK-EVT-{cur.fetchone()['n']}"
            cur.execute("""INSERT INTO bookings (booking_code, venue_id, user_id, booking_time, booking_date, start_time, duration_hours, status,
                           checkin_status, source, start_ts, end_ts, slot_key, requisition_id)
                           VALUES (%s,%s,%s,now(),%s,%s,%s,'approved','not_required','society_requisition',%s,%s,%s,%s)""",
                        (code, r["venue_id"], r["applicant_id"], r["booking_date"], r["start_time"], r["duration_hours"], start_dt, end_dt, r["venue_id"], rid))
        cur.execute("UPDATE society_requisitions SET status=%s, current_tier=%s, approval_chain=%s WHERE requisition_id=%s",
                    (new_status, 2 if tier == 1 and action == "approve" else tier, json.dumps(chain), rid))
        audit.log(cur, actor, "requisition.review", "requisition", rid, detail={"tier": tier, "action": action, "status": new_status, "comments": comments})
        etype = (REQUISITION_REJECTED if action == "reject" else REQUISITION_APPROVED if new_status == "approved" else REQUISITION_ADVANCED)
        events.emit(cur, etype, {"requisition_id": rid, "applicant_id": r["applicant_id"], "tier": tier, "status": new_status,
                                 "event_title": r["event_title"], "venue": r["venue_name"], "comments": comments, "reviewer": actor.user_id})
    return {"ok": True, "requisition_id": rid, "status": new_status, "tier_processed": tier,
            "message": f"Requisition {rid} {'rejected at' if action == 'reject' else 'approved at'} Tier {tier}. Status: {new_status}."}


@op("requisition.cancel", "requisition", "requisition_id")
def cancel_requisition(actor: Actor, requisition_id: str) -> dict:
    with db.tx() as cur:
        r = _load_req(cur, requisition_id, lock=True)
        if r["applicant_id"] != actor.user_id and not actor.has_scope("requisition"):
            raise Forbidden("Only the applicant can cancel this requisition.")
        if r["status"] in ("rejected", "cancelled"):
            raise RuleViolation(f"Requisition is already {r['status']}.")
        if r["status"] == "approved" and r["booking_date"] <= clock.today():
            raise RuleViolation("An approved event on or before today can no longer be cancelled online.")
        cur.execute("UPDATE society_requisitions SET status='cancelled' WHERE requisition_id=%s", (r["requisition_id"],))
        cur.execute("UPDATE bookings SET status='cancelled', slot_key=NULL, cancelled_at=now(), cancel_reason='requisition cancelled' WHERE requisition_id=%s AND status='approved'", (r["requisition_id"],))
        audit.log(cur, actor, "requisition.cancel", "requisition", r["requisition_id"])
        events.emit(cur, REQUISITION_CANCELLED, {"requisition_id": r["requisition_id"], "applicant_id": r["applicant_id"], "event_title": r["event_title"]})
    return {"ok": True, "requisition_id": r["requisition_id"], "status": "cancelled", "message": f"Requisition {r['requisition_id']} cancelled and any venue hold released."}
