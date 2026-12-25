---
name: campus-event-requisition
description: Recommend GIKI campus venues by headcount and facilities, verify society representation, submit individual or society venue requisitions, and track two-tier approval chains.
license: MIT
compatibility: g-cortex >= 2.0 (Google ADK SkillToolset)
allowed-tools: get_today recommend_venue list_societies list_my_societies submit_venue_reservation get_requisition_status
metadata:
  domain: requisitions
  subagent: requisition_management_subagent
  category: venue-events
---

# Campus Event & Venue Requisition Workflow

Follow this workflow when a student searches for an event venue, submits a society or individual room reservation, or checks requisition approval progress.

## Procedure
1. **Recommend data-backed venues** — call `recommend_venue` with the event description, headcount, and required AV/accessibility facilities so unsuitable, closed, or conflicting venues are excluded automatically.
2. **Clarify reservation type** — determine whether the reservation is `individual` (personal/group study) or `society` (on behalf of an official GIKI society). If `society`, verify the exact official society via `list_my_societies` or `list_societies`.
3. **Collect complete details before staging** — ensure venue ID, event title, concrete date (resolved via `get_today`), start time, duration, and expected attendees are known; ask concise follow-up questions for anything missing.
4. **Stage and explain approval tiers** — call `submit_venue_reservation` to run backend capacity, opening-hours, and conflict checks and stage the submission. Never claim a venue is booked immediately; explain that it awaits approval.

## Reference
See `references/approval-tiers.md` for GIKI's two-tier requisition approval flow.
