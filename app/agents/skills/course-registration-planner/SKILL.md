---
name: course-registration-planner
description: Plan clash-free semester course registrations by validating prerequisites, checking lecture and lab timetable conflicts, verifying credit limits, and staging registrations safely for user confirmation.
license: MIT
compatibility: g-cortex >= 2.0 (Google ADK SkillToolset)
allowed-tools: get_available_courses get_course_details check_prerequisites check_schedule_conflicts get_my_registrations get_my_timetable get_my_academic_record register_for_course drop_course recommend_electives
metadata:
  domain: courses
  subagent: course_management_subagent
  category: academic-planning
---

# Course Registration Planner

Follow this workflow whenever a student asks to plan their semester, check course eligibility, resolve timetable clashes, or register/drop courses.

## Procedure
1. **Inspect current state first** — call `get_my_registrations` and `get_available_courses` to see active enrolments, credit totals, and which courses are `available`, `blocked_prerequisites`, `full`, or `not_offered`.
2. **Validate prerequisite DAG** — before recommending or registering any course, call `check_prerequisites` so missing prerequisites are reported clearly from the student's real academic record.
3. **Check timetable conflicts** — call `check_schedule_conflicts` (or `get_my_timetable`) to detect lecture/lecture, lecture/lab, and lab/lab overlaps.
4. **Respect catalogue vs. term offerings** — courses marked `not_offered` belong to the official GIKI catalogue and may be explained, but can never be registered until scheduled.
5. **Stage one change at a time** — call `register_for_course` or `drop_course` to run the backend dry-run and stage a pending confirmation. Summarize the exact course code, credits, and post-change credit total, then wait for explicit user confirmation (`yes` / Confirm).

## Reference
See `references/credit-limits.md` for GIKI registration guardrails enforced by the backend service.
