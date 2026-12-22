"""Unified reporting dashboard. Each section is only produced for administrators holding the matching scope."""
from concurrent.futures import ThreadPoolExecutor

from app import config, db
from .actor import Actor
from . import billing, clock, settings


def _q(cur, sql: str, params=None) -> list[dict]:
    cur.execute(sql, params or ())
    return [dict(r) for r in cur.fetchall()]


def _q1(cur, sql: str, params=None) -> dict | None:
    cur.execute(sql, params or ())
    r = cur.fetchone()
    return dict(r) if r else None


def overview(actor: Actor) -> dict:
    actor.require_role("admin")
    out: dict = {"generated_at": clock.now().isoformat(timespec="seconds"), "sections": []}
    with db.tx() as cur:
        term = settings.get(cur, "current_term")
        out["term"] = term
        if actor.has_scope("academic"):
            out["sections"].append("courses")
            out["courses"] = {
                "totals": _q1(cur, """SELECT (SELECT COUNT(*) FROM courses) AS courses, (SELECT COUNT(*) FROM courses WHERE is_active) AS active,
                    (SELECT COUNT(*) FROM enrollments WHERE term=%s AND status='registered') AS registrations,
                    (SELECT COUNT(DISTINCT user_id) FROM enrollments WHERE term=%s AND status='registered') AS students_registered,
                    (SELECT COUNT(*) FROM users WHERE role='student' AND is_active) AS students""", (term, term)),
                "by_course": _q(cur, """SELECT c.course_code, c.title, c.capacity, c.category, c.is_active, COUNT(e.*) FILTER (WHERE e.status='registered') AS registered,
                    COUNT(e.*) FILTER (WHERE e.status='dropped') AS dropped FROM courses c LEFT JOIN enrollments e ON e.course_code=c.course_code AND e.term=%s
                    GROUP BY c.course_code ORDER BY registered DESC, c.course_code""", (term,)),
                "by_channel": _q(cur, "SELECT channel, COUNT(*) AS n FROM enrollments WHERE term=%s GROUP BY channel", (term,)),
                "by_category": _q(cur, """SELECT c.category, COUNT(e.*) AS n FROM enrollments e JOIN courses c USING (course_code) WHERE e.term=%s AND e.status='registered' GROUP BY c.category ORDER BY n DESC""", (term,)),
            }
        if actor.has_scope("mess"):
            out["sections"].append("mess")
            out["mess"] = {
                "mess_out_by_status": _q(cur, "SELECT status, COUNT(*) AS n FROM mess_out_requests GROUP BY status ORDER BY status"),
                "attendance_14d": _q(cur, """SELECT meal_date::text AS day, meal_type, COUNT(*) AS n FROM mess_ledger WHERE status='consumed' AND meal_date >= CURRENT_DATE - 13
                    GROUP BY meal_date, meal_type ORDER BY meal_date, meal_type"""),
                "entries_today": _q1(cur, "SELECT COUNT(*) AS n FROM mess_ledger WHERE status='consumed' AND meal_date=CURRENT_DATE")["n"],
            }
        if actor.has_scope("requisition"):
            out["sections"].append("requisitions")
            out["requisitions"] = {
                "by_status": _q(cur, "SELECT status, COUNT(*) AS n FROM society_requisitions GROUP BY status ORDER BY n DESC"),
                "by_society": _q(cur, "SELECT society_name, COUNT(*) AS n, COUNT(*) FILTER (WHERE status='approved') AS approved FROM society_requisitions GROUP BY society_name ORDER BY n DESC"),
                "pending_admin": _q1(cur, "SELECT COUNT(*) AS n FROM society_requisitions WHERE status='pending_admin_approval'")["n"],
            }
            out["sports"] = {
                "utilization": _q(cur, """SELECT v.venue_id, v.name, COALESCE(SUM(b.duration_hours) FILTER (WHERE b.status IN ('approved','checked_in')),0)::float AS booked_hours,
                    COUNT(b.*) FILTER (WHERE b.status='checked_in') AS checked_in, COUNT(b.*) FILTER (WHERE b.status='auto-released') AS no_shows,
                    COUNT(b.*) FILTER (WHERE b.status='cancelled') AS cancelled FROM venues v LEFT JOIN bookings b ON b.venue_id=v.venue_id AND b.source='sports_reservation'
                    AND b.start_ts >= now() - interval '30 days' WHERE v.category='sports' GROUP BY v.venue_id ORDER BY booked_hours DESC"""),
                "suspended_students": _q1(cur, "SELECT COUNT(*) AS n FROM no_show_records WHERE suspended")["n"],
            }
            out["equipment"] = {
                "by_status": _q(cur, "SELECT status, COUNT(*) AS n FROM lab_equipment GROUP BY status ORDER BY n DESC"),
                "overdue": _q(cur, """SELECT e.barcode, e.name, e.custodian_id, u.full_name, e.due_date FROM lab_equipment e JOIN users u ON u.user_id=e.custodian_id
                    WHERE e.status='in_custody' AND e.due_date < CURRENT_DATE ORDER BY e.due_date"""),
                "by_lab": _q(cur, "SELECT lab, COUNT(*) AS total, COUNT(*) FILTER (WHERE status='in_custody') AS in_custody FROM lab_equipment GROUP BY lab ORDER BY lab"),
            }
        if actor.has_scope("super"):
            out["sections"].append("activity")
            scalar_act = _q1(cur, """SELECT
                (SELECT COUNT(DISTINCT actor_id) FROM audit_log WHERE at >= now() - interval '7 days' AND actor_role='student') AS active_students_7d,
                (SELECT COUNT(*) FROM event_handler_runs WHERE status='failed') AS failed_event_handlers""")
            out["activity"] = {
                "daily_14d": _q(cur, """SELECT at::date::text AS day, COUNT(*) FILTER (WHERE outcome='success') AS ok, COUNT(*) FILTER (WHERE outcome<>'success') AS rejected
                    FROM audit_log WHERE at >= now() - interval '14 days' AND action NOT LIKE 'auth.%%' GROUP BY 1 ORDER BY 1"""),
                "by_channel": _q(cur, "SELECT channel, COUNT(*) AS n FROM audit_log WHERE at >= now() - interval '30 days' AND outcome='success' AND action NOT LIKE 'auth.%%' GROUP BY channel"),
                "active_students_7d": scalar_act["active_students_7d"],
                "failed_event_handlers": scalar_act["failed_event_handlers"],
                "users": _q(cur, "SELECT role, COUNT(*) AS n FROM users WHERE is_active GROUP BY role ORDER BY role"),
            }
    if actor.has_scope("mess"):
        out["mess"]["billing"] = billing.billing_summary(actor)
    return out


def student_dashboard(actor: Actor) -> dict:
    """Personal summary for the student home page (own data only).
    Runs independent domain reads concurrently and computes timetable conflicts in memory."""
    from . import billing, courses, mess, sports, equipment, notifications, requisitions

    def _courses_and_notes():
        regs = courses.my_registrations(actor)
        cl = regs["courses"]
        has_conflicts = any(courses.find_conflicts(cl[i], cl[j]) for i in range(len(cl)) for j in range(i + 1, len(cl)))
        unread = notifications.unread_count(actor)
        return regs, has_conflicts, unread

    def _mess_block():
        bill = billing.estimate_bill(actor)
        dep = billing.deposit_summary(actor)
        upcoming_out = [r for r in mess.list_mess_out(actor) if r["status"] in ("pending", "approved") and r["end_date"] >= clock.today()][:3]
        return {"bill": bill, "deposit": dep, "upcoming_mess_out": upcoming_out}

    def _facilities_block():
        q = sports.quota(actor)
        upcoming = [b for b in sports.my_bookings(actor, upcoming_only=True)][:5]
        eq = equipment.my_custody(actor)
        reqs = [r for r in requisitions.list_requisitions(actor, "mine") if r["status"].startswith("pending")][:5]
        return q, upcoming, eq, reqs

    workers = min(3, max(1, config.DB_POOL_MAX - 1))
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            f_c = ex.submit(_courses_and_notes)
            f_m = ex.submit(_mess_block)
            f_f = ex.submit(_facilities_block)
            regs, has_conflicts, unread = f_c.result()
            mess_data = f_m.result()
            q, upcoming, eq, reqs = f_f.result()
    else:
        regs, has_conflicts, unread = _courses_and_notes()
        mess_data = _mess_block()
        q, upcoming, eq, reqs = _facilities_block()

    return {
        "courses": {"term": regs["term"], "count": len(regs["courses"]), "credits": regs["total_credits"], "max_credits": regs["max_credits"], "has_conflicts": has_conflicts},
        "mess": mess_data,
        "bookings": upcoming, "quota": q,
        "equipment": eq,
        "requisitions": reqs,
        "unread_notifications": unread,
    }
