---
name: lab-equipment-and-sports-booking
description: Manage GIKI sports facility reservations under fair-use quotas and handle lab equipment inventory search, barcode custody lookup, checkout, and return workflows.
license: MIT
compatibility: g-cortex >= 2.0 (Google ADK SkillToolset)
allowed-tools: get_today list_sports_facilities check_sports_availability get_my_booking_quota book_sports_facility get_my_bookings cancel_sports_booking list_available_equipment list_unavailable_equipment lookup_equipment_by_barcode get_equipment_custody_history get_my_equipment checkout_lab_equipment return_lab_equipment
metadata:
  domain: requisitions
  subagent: requisition_management_subagent
  category: facilities-custody
---

# Lab Equipment Custody & Sports Booking Workflow

Follow this workflow for sports court bookings, quota/strike checks, and lab equipment barcode lookup, borrowing, or returns.

## Sports Facility Reservations
1. **Resolve date & facility ID** — call `get_today` and `list_sports_facilities` to identify the exact date and facility code (e.g., `SPORTS_C1`).
2. **Verify quota and free slots** — check `get_my_booking_quota` (daily/weekly hours and no-show strikes) and `check_sports_availability`.
3. **Stage booking cleanly** — call `book_sports_facility` with a concrete `HH:MM` start time and await user confirmation.

## Lab Equipment Barcode Custody
1. **Search before borrowing** — call `list_available_equipment` (with search keywords such as `FPGA` or `oscilloscope`) or `lookup_equipment_by_barcode` (`BAR-...`) to confirm availability.
2. **Respect custody privacy** — if an item is `in_custody` by another student and custodian details are redacted by the backend, state that custody details are private to the holder and lab staff.
3. **Stage checkout/return** — confirm the item barcode and purpose, then stage `checkout_lab_equipment` or `return_lab_equipment` for explicit user confirmation.
