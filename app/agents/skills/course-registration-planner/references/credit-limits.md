# GIKI Course Registration Guardrails

- **Prerequisite DAG**: All prerequisite courses must be completed in the student's academic history; circular prerequisites are rejected at the service layer.
- **Timetable Clashes**: Both lecture slots and lab slots are checked for overlapping days and times.
- **Seat Capacity**: Full sections cannot be bypassed by the assistant.
- **Confirmation Gate**: Every `register_for_course` and `drop_course` call stages a pending action (`status: awaiting_user_confirmation`) and executes only after deterministic user confirmation.
