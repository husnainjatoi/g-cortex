"""Round 3: venue data and recommendations, opening hours, and the lab-equipment inventory (search, lifecycle, provenance, RBAC)."""
import datetime

import pytest

from app import db, seed_facilities
from app.services import clock, equipment, requisitions as rq
from app.services.errors import Forbidden, NotFound, RuleViolation, ValidationFailed


def day(n):
    return (clock.today() + datetime.timedelta(days=n)).isoformat()


# ── Venue data ──────────────────────────────────────────────

def test_venue_catalogue_is_varied_complete_and_marked():
    venues = [v for v in db.query("SELECT * FROM venues WHERE is_active AND category <> 'sports'")]
    cats = {v["category"] for v in venues}
    assert len(venues) >= 25 and {"auditorium", "lecture_hall", "seminar_hall", "conference_room", "social_space", "event_space", "lab"} <= cats
    assert all(v["building"] and v["event_types"] and v["open_from"] and v["open_until"] and v["data_source"] for v in venues)
    assert len({v["building"] for v in venues}) >= 10


def test_official_facts_are_used_and_cited():
    aha = db.query_one("SELECT * FROM venues WHERE venue_id='AHA_AUDI'")
    assert aha["capacity"] == 535 and aha["data_source"] == "official"                       # the team's estimate of 300 contradicted the prospectus
    assert "Graduate Prospectus" in aha["source_ref"] and "Student Handbook" in aha["source_ref"]
    assert "Facilitation Department" in aha["restrictions"]
    nab = db.query_one("SELECT * FROM venues WHERE venue_id='NAB_LH1'")
    assert nab["data_source"] == "synthetic" and "estimated" in nab["source_ref"]           # names from the prospectus, sizes estimated
    lh = {v["name"] for v in db.query("SELECT name FROM venues WHERE venue_id LIKE 'FCSE_LH%%'")}
    from app.seed_catalogue import DEPARTMENTS
    assert lh <= set(DEPARTMENTS["FCSE"]["rooms"])                                          # the same room names as the course timetable


def test_seeding_is_idempotent_and_keeps_administrator_edits(actors):
    rq.update_venue(actors["req"], "SEM_HALL_1", capacity=140, restrictions="Office rule")
    before = db.query("SELECT * FROM venues ORDER BY venue_id")
    n_eq = db.query_one("SELECT COUNT(*) AS n FROM lab_equipment")["n"]
    out = seed_facilities.seed(actors["req"])
    assert out == {"venues_added": 0, "venues_updated": 0, "equipment_added": 0}
    assert db.query("SELECT * FROM venues ORDER BY venue_id") == before
    assert db.query_one("SELECT COUNT(*) AS n FROM lab_equipment")["n"] == n_eq
    row = db.query_one("SELECT capacity, restrictions, data_source FROM venues WHERE venue_id='SEM_HALL_1'")
    assert row == {"capacity": 140, "restrictions": "Office rule", "data_source": "admin"}
    rq.update_venue(actors["req"], "SEM_HALL_1", capacity=120)


def test_admin_venue_fields_validation_and_rbac(actors):
    with pytest.raises(Forbidden):
        rq.update_venue(actors["s1"], "NAB_LH2", building="X")
    with pytest.raises(ValidationFailed):
        rq.update_venue(actors["req"], "NAB_LH2", open_from="21:00", open_until="08:00")
    v = rq.create_venue(actors["req"], "ZZ_ROOM", "Test Room", 20, "meeting_room", "whiteboard", building="Test Block", event_types="meeting",
                        open_from="09:00", open_until="17:00", wheelchair_accessible=True)
    try:
        assert v["building"] == "Test Block" and v["data_source"] == "admin" and str(v["open_from"])[:5] == "09:00"
    finally:
        with db.tx() as cur:
            cur.execute("DELETE FROM venues WHERE venue_id='ZZ_ROOM'")


# ── Recommendations ─────────────────────────────────────────

@pytest.mark.parametrize("text,n,expected_type", [
    ("guest lecture on robotics with a projector", 90, "seminar"),
    ("society cabinet meeting with video conferencing", 12, "meeting"),
    ("career fair with company stalls", 300, "exhibition"),
    ("farewell dinner for the batch", 50, "social"),
    ("annual cultural festival concert", 450, "cultural"),
])
def test_recommendations_fit_the_event(actors, text, n, expected_type):
    r = rq.recommend_venue(actors["s1"], text, n)
    assert r["event_type"] == expected_type and r["recommendations"]
    top = r["recommendations"][0]
    assert top["capacity"] >= n and expected_type in top["event_types"], top
    assert all(x["capacity"] >= n for x in r["recommendations"])


def test_capacity_fit_and_variety():
    r = rq.recommend_venue(None, "seminar with projector and microphone", 70, "projector, microphone")
    recs = r["recommendations"]
    assert len(recs) == 5 and recs[0]["capacity"] < 200                                       # a 535-seat auditorium is not the best home for 70 people
    buildings = [x["building"] for x in recs]
    assert max(buildings.count(b) for b in buildings) <= 2                                    # suggestions from different buildings
    assert set(recs[0]["matched_facilities"]) and not recs[0]["missing_facilities"]


def test_missing_facilities_and_step_free_access_are_reported(actors):
    r = rq.recommend_venue(actors["s1"], "hackathon kickoff, wheelchair accessible please", 30, "computers, stage")
    assert r["needs_step_free_access"] is True
    assert all(x["accessible"] for x in r["recommendations"])
    assert any(e["reason"] == "no step-free access" for e in r["excluded"])                    # e.g. the first-floor hardware lab
    assert any("stage" in x["missing_facilities"] for x in r["recommendations"])


def test_availability_opening_hours_and_alternatives(actors, at):
    when, start = day(5), "10:00"
    with db.tx() as cur:   # an approved booking for the best seminar room at the requested time
        cur.execute("""INSERT INTO bookings (booking_code, venue_id, user_id, booking_time, booking_date, start_time, duration_hours, status, source, start_ts, end_ts)
                       VALUES ('ZZ-BOOK-1','FCSE_SEMINAR','2024405',now(),%s,'10:00',2,'approved','requisition', %s::date + time '10:00', %s::date + time '12:00')""", (when, when, when))
    try:
        r = rq.recommend_venue(actors["s1"], "tech workshop for the FCSE society", 80, "projector", when, start, 2)
        assert all(x["venue_id"] != "FCSE_SEMINAR" for x in r["recommendations"])
        busy = next(e for e in r["excluded"] if e["venue_id"] == "FCSE_SEMINAR")
        assert busy["reason"] == "already booked at that time" and busy["next_free"] == "12:00"
        assert all(x["available_in_window"] for x in r["recommendations"])
        late = rq.recommend_venue(actors["s1"], "study group", 8, "", when, "22:30", 1)          # most rooms are closed by then
        assert any(e["reason"].startswith("closed at that time") for e in late["excluded"])
        assert all(x["open_hours"] >= "" for x in late["recommendations"])
    finally:
        with db.tx() as cur:
            cur.execute("DELETE FROM bookings WHERE booking_code='ZZ-BOOK-1'")


def test_pending_requests_are_shown_but_do_not_block(actors, at):
    when = day(6)
    r1 = rq.submit_requisition(actors["s2"], "NAB_LH2", "Robotics talk", when, "14:00", 2, 60, "", reservation_type="individual")
    try:
        r = rq.recommend_venue(actors["s1"], "guest lecture", 100, "", when, "14:30", 1, venue_type="lecture_hall")
        hit = next(x for x in r["recommendations"] if x["venue_id"] == "NAB_LH2")
        assert hit["pending_requests"] == 1 and "awaiting approval" in hit["availability"]
    finally:
        rq.cancel_requisition(actors["s2"], r1["requisition_id"])


def test_reservations_respect_opening_hours_and_capacity(actors, at):
    with pytest.raises(RuleViolation) as e:
        rq.submit_requisition(actors["s1"], "LIB_DISC", "Late study", day(4), "22:30", 1, 6, "", reservation_type="individual")
    assert e.value.code == "venue_closed"
    with pytest.raises(RuleViolation) as e:
        rq.submit_requisition(actors["s1"], "NAB_CONF2", "Big meeting", day(4), "10:00", 1, 40, "", reservation_type="individual")
    assert e.value.code == "capacity_exceeded"
    ok = rq.submit_requisition(actors["s1"], "LIB_DISC", "Group study", day(4), "18:00", 2, 6, "", reservation_type="individual", dry_run=True)
    assert ok["ok"] and ok["dry_run"]


# ── Equipment ───────────────────────────────────────────────

def test_inventory_is_populated_useful_and_unique():
    rows = db.query("SELECT * FROM lab_equipment")
    assert len(rows) >= 150 and len({r["barcode"] for r in rows}) == len(rows)
    cats = {r["category"] for r in rows}
    for need in ("FPGA Boards", "Microcontrollers", "Single-Board Computers", "Digital ICs & Logic Gates", "Components", "Sensors", "Oscilloscopes",
                 "Function Generators", "Multimeters", "Power Supplies", "Prototyping", "Networking", "Communication & RF"):
        assert need in cats, need
    gen = [r for r in rows if r["data_source"] == "synthetic"]
    assert all(r["model"] and r["description"] and r["lab"] and r["condition"] in ("good", "fair", "damaged") for r in gen)
    assert all(r["status"] == "under_repair" for r in gen if r["condition"] == "damaged")     # nothing damaged is offered for loan
    assert any(r["quantity"] >= 50 and r["unit"] == "pcs" for r in gen)                       # packs (LEDs, ICs) carry their quantity
    from app.seed_catalogue import DEPARTMENTS
    official_labs = {lab for d in DEPARTMENTS.values() for lab in d["labs"]}
    assert {r["lab"] for r in gen} <= official_labs                                             # placed in labs the prospectus lists


def test_search_and_filters(actors):
    s = actors["s1"]
    fpga = equipment.list_equipment(s, q="fpga")
    assert fpga and all("fpga" in (r["name"] + r["category"] + (r["model"] or "")).lower() for r in fpga)
    two = equipment.list_equipment(s, q="arduino embedded")                                     # every word must match somewhere
    assert two and all("arduino" in (r["name"] + (r["model"] or "") + (r["description"] or "")).lower() and "embedded" in (r["name"] + r["lab"] + (r["category"] or "") + (r["description"] or "")).lower() for r in two)
    osc = equipment.list_equipment(s, category="Oscilloscopes", status="available")
    assert osc and all(r["category"] == "Oscilloscopes" and r["status"] == "available" for r in osc)
    lab = equipment.list_equipment(s, lab="Cybersecurity Lab")
    assert lab and {r["category"] for r in lab} == {"Networking"}
    summary = equipment.inventory_summary(s)
    assert summary["total"] >= 150 and summary["available"] <= summary["total"] and "Embedded Systems Lab" in summary["labs"]


def test_checkout_and_return_lifecycle_with_new_inventory(actors):
    s = actors["s1"]
    item = equipment.list_equipment(s, category="FPGA Boards", status="available")[0]
    out = equipment.checkout(s, item["barcode"], "Digital design project", 5)
    assert out["ok"] and equipment.lookup(s, item["barcode"])["status"] == "in_custody"
    hidden = equipment.lookup(actors["s2"], item["barcode"])
    assert hidden["custodian_id"] is None and hidden["purpose"] is None                        # custody stays private
    with pytest.raises(RuleViolation):
        equipment.checkout(actors["s2"], item["barcode"], "Also me", 3)
    with pytest.raises(Forbidden):
        equipment.return_equipment(actors["s2"], item["barcode"], "good")
    back = equipment.return_equipment(s, item["barcode"], "good")
    assert back["status"] == "available"
    assert [r["action"] for r in db.query("SELECT action FROM equipment_custody_log WHERE barcode=%s ORDER BY log_id", (item["barcode"],))][-2:] == ["checkout", "return"]
    damaged = next(r for r in db.query("SELECT barcode FROM lab_equipment WHERE status='under_repair' AND data_source='synthetic'"))
    with pytest.raises(RuleViolation):
        equipment.checkout(s, damaged["barcode"], "Try", 2)


def test_item_limit_still_applies(actors):
    s = actors["s1"]
    items = [r["barcode"] for r in equipment.list_equipment(s, category="Multimeters", status="available")[:4]]
    for b in items[:3]:
        equipment.checkout(s, b, "Lab work", 3)
    with pytest.raises(RuleViolation) as e:
        equipment.checkout(s, items[3], "One more", 3)
    assert e.value.code == "item_limit"


def test_admin_equipment_fields_and_rbac(actors):
    with pytest.raises(Forbidden):
        equipment.create_equipment(actors["s1"], "ZZ-NEW-01", "Thing", "Embedded Systems Lab")
    with pytest.raises(ValidationFailed):
        equipment.create_equipment(actors["req"], "ZZ-NEW-01", "Thing", "Embedded Systems Lab", quantity=0)
    e = equipment.create_equipment(actors["req"], "ZZ-NEW-01", "Resistor pack", "Analog Electronics Lab", "Components", model="1/4 W assortment", quantity=200, unit="pcs",
                                   description="Assorted resistors")
    try:
        assert (e["model"], e["quantity"], e["unit"], e["data_source"]) == ("1/4 W assortment", 200, "pcs", "admin")
        u = equipment.update_equipment(actors["req"], "ZZ-NEW-01", quantity=150)
        assert u["quantity"] == 150
        with pytest.raises(Conflict_ := __import__("app.services.errors", fromlist=["Conflict"]).Conflict):
            equipment.create_equipment(actors["req"], "zz-new-01", "Dup", "Analog Electronics Lab")   # barcodes are unique (case-insensitive input)
    finally:
        with db.tx() as cur:
            cur.execute("DELETE FROM equipment_custody_log WHERE barcode='ZZ-NEW-01'"); cur.execute("DELETE FROM lab_equipment WHERE barcode='ZZ-NEW-01'")


def test_unknown_barcode(actors):
    with pytest.raises(NotFound):
        equipment.lookup(actors["s1"], "GIK-NOPE-99")
