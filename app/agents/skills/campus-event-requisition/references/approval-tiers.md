# GIKI Multi-Tier Requisition Approval Chain

1. **Tier 1 — Faculty Advisor**: Reviews society authority, event scope, and venue suitability.
2. **Tier 2 — Directorate of Student Affairs (Admin)**: Performs final verification and approves the reservation.
3. **Outbox Event Propagation**: Upon final approval, G-Cortex atomically creates the venue booking (protected by PostgreSQL exclusion constraints against double-booking) and sends in-app notifications.
