# GIKI Shared-Cost Mess Billing Formula

- **No advance payment, no rebates**: Students are billed post-consumption based on verified turnstile TOTP QR entries in `mess_ledger`.
- **Days-in calculation**: A "day in" is any calendar day with at least one verified meal entry.
- **Shared-cost estimate**:
  `Estimated Bill = (Month Total Food Expenditure) × (Student Days In ÷ All Students Days In)`
- **Fallback before month-end expenditure**: Uses the cost per student-day of the most recent recorded month and discloses the basis month.
- **Finalized invoices**: Generated once per student per month (immutable in PostgreSQL) and settled via bank challan + Mess Office receipt verification.
