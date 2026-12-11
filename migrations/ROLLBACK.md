# Rollback / recovery notes

Migrations are forward-only and **additive** (no existing column, table or row of the original project is dropped or rewritten, apart from the
documented removal of exact-duplicate `mess_ledger` rows in 001 and the retired rebate *settings* in 003).

Before applying a migration to a database that holds real data, take a dump:

    pg_dump "$DATABASE_URL" > gcortex_before_migration.sql

To recover, restore that dump into an empty database (`psql -f gcortex_before_migration.sql`). To undo only the additions of a migration
without restoring, these statements reverse it (no data from the original application lives in these objects):

* **005** `ALTER TABLE knowledge_sources DROP COLUMN full_text;`
* **004** `DROP TABLE course_import_flags, course_sources, knowledge_runs, knowledge_chunks, knowledge_sources;`
  `ALTER TABLE courses DROP COLUMN catalog_only, DROP COLUMN department, DROP COLUMN lecture_hours, DROP COLUMN lab_hours;`
  (catalogue-only courses imported from GIKI must be deleted first: `DELETE FROM courses WHERE catalog_only;` after removing their prerequisite rows)
* **003** `DROP TABLE mess_clearances, mess_deposit_transactions, mess_deposit_accounts, mess_payments, mess_challans, mess_invoice_adjustments, mess_invoices, mess_rates;`
  Invoices are financial records and carry a delete-blocking trigger by design - export them before dropping. The legacy rebate data
  (`mess_rebates`, `mess_out_requests.est_rebate_pkr`, `rebated` ledger rows) was left untouched, so no rebate history is lost.

The retired settings (`mess_daily_rate`, `mess_min_days`, `mess_notice_days`) were configuration only and can be re-inserted into
`system_settings` if ever needed.

## 006 – 009 (rounds 2-3)
Take a dump first (`pg_dump "$DATABASE_URL" > before.sql`). To undo only the additions:
* **009** `DROP TABLE student_course_progress; ALTER TABLE degree_minors DROP COLUMN course_pool, DROP COLUMN requirements_stated; ALTER TABLE academic_programs DROP COLUMN review_notes;`
  `DROP INDEX uq_program_course, uq_program_slot;` then `ALTER TABLE program_courses DROP COLUMN track_id, DROP COLUMN coreq_text, DROP COLUMN lab_of, DROP COLUMN credit_derived, DROP COLUMN slot_code, DROP COLUMN prereq_status;`
  and re-create the two original unique indexes from 006. Imported official courses can be removed with `DELETE FROM courses WHERE origin='official' AND catalog_only AND course_code NOT IN (SELECT course_code FROM course_history)` after deleting their prerequisite/source rows. Demo progress rows: `DELETE FROM course_history WHERE term='Demo assumption'`.
* **008** `DROP INDEX uq_mess_expenses_one_active_per_month; ALTER TABLE mess_expenses DROP COLUMN status, DROP COLUMN supersedes_id, DROP COLUMN correction_reason;` (expenditure history is a financial record: export `mess_expenses` first).
* **006/007** added societies, reservation types, document-version columns, `academic_programs`, `program_courses`, `program_tracks`, the shared-cost billing mode and the 15,000 deposit records; they only add objects and rows, nothing of the original schema is altered. Remove the deposit rows with `DELETE FROM mess_deposit_transactions WHERE reference LIKE 'ADMISSION-%'` if ever required.

## 012 (Ask GIKI)
**012** replaces the global `knowledge_chunks UNIQUE(content_hash)` with `UNIQUE(source_id, content_hash)` so a passage repeated in two
editions keeps its provenance in each. It is idempotent (some development databases already had the per-source constraint from a withdrawn
`011_policy_sources.sql`). To undo, first remove the duplicate rows the old rule could not hold, keeping the oldest copy:
`DELETE FROM knowledge_chunks a USING knowledge_chunks b WHERE a.content_hash=b.content_hash AND a.chunk_id>b.chunk_id;`
then `ALTER TABLE knowledge_chunks DROP CONSTRAINT knowledge_chunks_source_id_content_hash_key; ALTER TABLE knowledge_chunks ADD UNIQUE (content_hash);`
and restore `ON CONFLICT (content_hash)` in `app/services/knowledge.py`. Answers are composed at request time, so no other data changes.

## 013 (academic records)
**013** adds `course_history.attempt` (primary key becomes `(user_id, course_code, attempt)`), `source` (`registrar`/`seed`/`synthetic`),
`recorded_at` and a CHECK on the official grade list; widens `courses.slot/lab_slot` to 60 characters and adds `room`, `lab_room`,
`offering_source`, `instructor_verified`. Take a dump first. Generated data can be removed without touching anything else:
`python -m app.cli synthetic-offerings <PROGRAMME> --semesters ... --clear` and `DELETE FROM course_history WHERE source='synthetic'`.
To undo the schema: keep only the latest attempt (`DELETE FROM course_history a USING course_history b WHERE a.user_id=b.user_id AND
a.course_code=b.course_code AND a.attempt<b.attempt;`), then `ALTER TABLE course_history DROP CONSTRAINT course_history_pkey,
DROP CONSTRAINT course_history_grade_check, DROP COLUMN attempt, DROP COLUMN source, DROP COLUMN recorded_at; ALTER TABLE course_history
ADD PRIMARY KEY (user_id, course_code);` and `ALTER TABLE courses DROP COLUMN room, DROP COLUMN lab_room, DROP COLUMN offering_source,
DROP COLUMN instructor_verified;` (shorten the slot columns only if no value exceeds 30 characters).

## 014 (complete course details)
**014** adds `courses.staffing_source` and `courses.description_source` only. Generated values can be withdrawn without touching
official or office-entered data: `UPDATE courses SET instructor=NULL, room=NULL, lab_room=NULL, staffing_source=NULL WHERE staffing_source='synthetic';`
and `UPDATE courses SET description=NULL, description_source=NULL WHERE description_source='generated';`. The previous description texts
are not kept in the database (the `catalogue.complete` audit entry records counts only): restore them from the pre-014 dump if needed.
Schema: `ALTER TABLE courses DROP COLUMN staffing_source, DROP COLUMN description_source;`.

## 015 (venues and equipment)
**015** only adds columns (venue building, accessibility, equipment, event types, restrictions, opening hours, provenance; equipment
model, quantity, unit, description, provenance), a status CHECK on `lab_equipment` and two indexes. Generated rows can be removed without
touching team or office data: `DELETE FROM venues WHERE data_source='synthetic' AND venue_id NOT IN (SELECT venue_id FROM bookings UNION SELECT venue_id FROM society_requisitions);`
and, for equipment never lent out, `DELETE FROM equipment_custody_log WHERE barcode LIKE 'GIK-%' AND action='admin_update'; DELETE FROM lab_equipment WHERE data_source='synthetic' AND status <> 'in_custody' AND barcode NOT IN (SELECT barcode FROM equipment_custody_log);`.
The A.H.A. Auditorium capacity was corrected from the team estimate 300 to the official 535 (restore from the pre-015 dump if needed).
Schema: drop the added columns, `lab_equipment_status_check`, `venues_open_hours_check`, `idx_lab_equipment_lab`, `idx_lab_equipment_category`.

## 016 (dining QR lifecycle)
**016** adds `mess_qr_issuances` (one active and one redeemed QR per student, date and meal, enforced by two partial unique indexes)
and the columns `meal_date`, `issuance_id` (plus `qr_id`, `entry_id` where the withdrawn 010 had not already added them) to
`mess_qr_redemptions`. No existing row is changed; `mess_ledger` (attendance) is untouched. Code before 016 ignores the new table and
columns, but its four-part QR payload is rejected by the new code, so roll back code and schema together.
Schema: `DROP INDEX IF EXISTS uq_qr_redemption_issuance; ALTER TABLE mess_qr_redemptions DROP COLUMN issuance_id, DROP COLUMN meal_date;
DROP TABLE mess_qr_issuances;` (leave `qr_id`/`entry_id`: the dev DB had them before 016).
