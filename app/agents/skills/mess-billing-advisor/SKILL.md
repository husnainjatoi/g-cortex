---
name: mess-billing-advisor
description: Explain GIKI shared-cost monthly mess bill estimates, finalized invoices, outstanding dues, payment receipt submission, refundable security deposits, and final graduation clearance.
license: MIT
compatibility: g-cortex >= 2.0 (Google ADK SkillToolset)
allowed-tools: get_today get_my_estimated_mess_bill get_my_mess_invoices get_my_mess_invoice get_my_security_deposit get_my_outstanding_mess_dues submit_mess_payment_receipt request_final_mess_clearance
metadata:
  domain: mess
  subagent: mess_management_subagent
  category: billing-finance
---

# Mess Billing & Security Deposit Advisor

Follow this workflow whenever a student asks about their monthly mess bill, past invoices, bank challan receipts, security deposit, or graduation clearance.

## Procedure
1. **Resolve dates accurately** — call `get_today` before interpreting "this month", "last month", or relative periods.
2. **Fetch backend-computed figures only** — call `get_my_estimated_mess_bill`, `get_my_mess_invoices`, or `get_my_outstanding_mess_dues`. Never estimate or calculate rupee totals manually.
3. **State the estimate disclaimer** — for any open month, clearly label the figure as an **ESTIMATE (not an invoice)** and relay the backend disclaimer and basis month.
4. **Separate security deposit from monthly bills** — explain via `get_my_security_deposit` that the PKR 15,000 refundable security deposit is held for the stay, is not prepaid credit, and is never auto-deducted for monthly bills.
5. **Stage financial submissions safely** — `submit_mess_payment_receipt` and `request_final_mess_clearance` only stage requests for Mess Office verification and require explicit user confirmation.

## Reference
See `references/billing-formula.md` for GIKI's shared-cost billing rules.
