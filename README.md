# G-Cortex — Campus Operating System for GIKI

G-Cortex is a campus management portal with an integrated multi-agent AI assistant. Students, faculty and administrators sign in to one
website to manage **courses**, **mess**, and **campus resources (requisitions, sports, lab equipment)** — manually through the portal, or by
asking the assistant to do the same thing for them.

> **One backend, two interfaces.** The portal pages and the assistant call the *same* service layer, authenticated by the *same* session,
> authorised by the *same* RBAC rules, writing to the *same* PostgreSQL database. There is no second implementation of any rule.

## Promo Video

[![Watch the G-Cortex Promo Video](docs/media/promo-thumbnail.png)](docs/media/G_Cortex_Promo_Video.mp4)

> Click the preview above to open [`docs/media/G_Cortex_Promo_Video.mp4`](docs/media/G_Cortex_Promo_Video.mp4) (0:54, 1080p), or [download the video directly](https://raw.githubusercontent.com/husnainjatoi/g-cortex/main/docs/media/G_Cortex_Promo_Video.mp4).

```
 Browser (SPA)                          Chat widget (every page)
      │  cookie session                       │  cookie session
      ▼                                       ▼
 REST API (FastAPI)  ───────────────►  Central Orchestrator ──► Course / Mess / Requisition subagents (Google ADK)
      │                                                              │  explicit, user-bound TOOLS only
      ▼                                                              ▼
 ┌────────────────────────────  app/services  (shared business logic)  ────────────────────────────┐
 │ auth · courses · mess · requisitions · sports · equipment · reports · settings · audit · events │
 └───────────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                                 ▼
                       PostgreSQL (+ pgvector) — single source of truth, append-only audit log
```

## Technologies
FastAPI · PostgreSQL 14+ (btree_gist, pgcrypto, pgvector extension available) · psycopg2 · Google ADK + Gemini · vanilla-JS SPA (no build step) · pytest.

## Quick start
```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
createdb gcortex_db                                   # PostgreSQL with pgvector; set DATABASE_URL in a root .env if not the default
python -m app.migrate && python seed_db.py && python -m app.seed_portal && python -m app.cli complete-catalogue
python -m app.cli set-password ADMIN01                # administrator password (hidden prompt)
python -m app.cli provision-all --yes                 # one-time temporary passwords for students/faculty (printed once)
uvicorn main:app --reload                             # http://localhost:8000/
pytest -m "not llm and not network"                   # offline suite against the separate gcortex_test database
```

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
createdb gcortex_db                         # PostgreSQL with the `vector` extension installed
```

### Environment variables
Put these in a root `.env` (git-ignored). The legacy `app/agents/*/.env` files are still read as a fallback.

| Variable | Purpose | Default |
|---|---|---|
| `DATABASE_URL` | PostgreSQL connection string | `postgresql://postgres:postgres@localhost/gcortex_db` |
| `GEMINI_API_KEY` / `GOOGLE_API_KEY` | Model access for the assistant | – (assistant reports it is unavailable) |
| `ASSISTANT_MODEL` | Gemini model name | `gemini-3.5-flash-lite` |
| `ASK_GIKI_SYNTHESIS` | `false` disables model-written Ask GIKI answers (extractive answers only) | `true` |
| `SESSION_TTL_HOURS` | Sign-in session lifetime | `12` |
| `COOKIE_SECURE` | Set `true` behind HTTPS | `false` |
| `GATE_API_KEY` | Shared secret for the gate-controller REST integration | unset (integration disabled) |
| `MAX_FAILED_LOGINS` / `LOCKOUT_MINUTES` | Account lockout policy | `5` / `15` |
| `BACKGROUND_JOBS` | No-show sweeper and event retry loop | `true` |

### Database setup and migrations
```bash
python -m app.migrate          # applies migrations/000…NNN (forward-only, one transaction each, tracked in schema_migrations)
python seed_db.py              # reference campus data: users, courses, menu, venues, societies, equipment
python -m app.seed_portal      # non-secret reference data: instructors, lab slots, academic history, society memberships
python -m app.knowledge refresh   # OPTIONAL but recommended: crawl giki.edu.pk (official sources only), index Ask GIKI, import the course catalogue
```
Migrations add credentials, admin scopes, revocable sessions, enrolments, course history, mess-out records, TOTP redemptions, booking
**exclusion constraints** (no double booking), a transactional event outbox, notifications and an **append-only audit log** (database trigger
rejects UPDATE/DELETE/TRUNCATE). Migration 003 adds monthly billing (immutable invoices, payments, challans, deposit ledger, clearances);
004/005 add the official-GIKI knowledge base (pgvector) and course provenance. All migrations are additive: the retired rebate tables
(`mess_rebates`, `rebated` ledger rows, `est_rebate_pkr`) are kept **read-only for audit** and are never written.

### Provisioning accounts (no credentials live in source code)
Roles are stored in `users.role` and `admin_scopes`; the login page never selects a role.
```bash
python -m app.cli provision-all                  # preview: students/faculty without a password of their own (never admins)
python -m app.cli provision-all --yes            # ... issue them random temporary passwords, printed once
python -m app.cli reset-initial 2024405 FAC001   # new temporary password(s) for selected accounts; --yes needed to replace a password the user chose
python -m app.cli create-admin ADMIN02 registrar@giki.edu.pk "Registrar Office" --scopes academic
python -m app.cli create-student 2024999 u2024999@giki.edu.pk "New Student"   # prints its temporary password once
python -m app.cli set-password ADMIN01              # hidden prompt, or GCORTEX_PASSWORD env var; never a CLI argument
```
Temporary passwords are 12 random characters (no 0/O/1/l/I), never derived from personal data, stored only as scrypt hashes, shown once
on the terminal or in the portal (never written to a file by the tool) and must be changed at first sign-in; nobody can retrieve them later.
In the portal, **Users & Roles** shows each account's password state (no password / temporary / own password); *Provision accounts* and
multi-account resets show a server-side preview first and run only with that preview's confirmation (replacing passwords users chose
themselves needs an extra acknowledgement); the new passwords are shown once. Administrator accounts are
never included in these resets (no accidental lock-out) and keep the `ADMIN_INITIAL_PASSWORD` bootstrap / `set-password` route.
Admin scopes separate responsibilities: `academic` (courses), `mess`, `requisition` (approvals, venues, sports, equipment) and `super`
(users, settings, audit; implies all). Administrators can later manage users from **Users & Roles** in the portal.

### Run
```bash
uvicorn main:app --reload        # portal at http://localhost:8000/   ·   API docs at /docs   ·   health at /health
```

### Tests
```bash
pytest -m "not llm and not network"   # services, billing, HTTP/RBAC, concurrency, audit, events, routing fallback, parser/import, headless-Chrome navigation
pytest -m network                     # downloads the official Student Handbook from giki.edu.pk, embeds it and tests Ask GIKI against it
pytest -m llm                         # cross-interface + routing tests that call the real Gemini model (slow; free tier ~15 requests/min, tests back off)
```
The frontend test (`tests/test_frontend.py`) drives headless Chrome through puppeteer (set `CHROME` / `PUPPETEER` if not auto-detected) and is skipped when unavailable.
Tests never use mocked service responses. They run against a throwaway `gcortex_test` database derived from `DATABASE_URL`.

## Using the portal
Navigation is a **top bar** (brand left; sections; notifications, assistant and account on the right; dropdowns group related pages; it collapses to a hamburger on small screens). Only sections the signed-in user may use are shown — the backend still enforces every permission.
* **Student** — *Dashboard*; *Courses* (catalogue with prerequisite/clash warnings, register/drop, timetable (rooms; sessions may differ by day, e.g. `M 09:00-10:30; Th 11:00-12:30`), course details (catalogue vs this term's offering), elective recommender, what-if simulator, **Ask GIKI** (one answer with a link to the official source), academic record by term with GPA/CGPA); *Mess* (**monthly bill estimate**, invoices + challan + receipt submission, **security deposit** and final clearance, dining QR, meal records/macros/allergens, mess-out declarations); *Requisitions*; *Facilities* (Sports Booking, Lab Equipment); *AI Assistant*; notifications and activity from the bell/account menu.
* **Faculty** — advisor approval queue (Tier 1), mess demand forecast.
* **Administrator** — dashboard of pending work; *Academics* (course administration, **Official GIKI Data** refresh and review flags); *Student Management*; *Mess Administration* (rates, invoice generation, payment verification, deposits, final clearance, attendance, menu, forecast, gate-pass sync); *Requisition Approvals*; *Resources* (sports & venues, equipment); *Reports & System* (charts, rules, audit & events).

## Mess billing and security deposit
GIKI students pay **nothing in advance** (the old rebate model is gone from code, API, UI and assistant). The billing basis is **shared cost**:
1. Every verified turnstile entry (TOTP QR, single-use, anti-passback) is one consumed meal in `mess_ledger`; duplicates/invalid scans can never be counted.
   The Mess Office sees every student's estimate for a month under *Mess Administration → Student estimates* (`GET /api/mess/admin/estimates`), computed by the same rule as the student's own view.
2. The Mess Office records the **total food expenditure of a month once** (*Mess Administration → Food expenditure*). There is exactly one active record per month (database unique index); a **correction** needs a reason, keeps the old figure as `superseded`, records who changed it and is audited. Months that already have invoices are locked.
3. **Estimated bill = month's total food expenditure × the student's days in ÷ all students' days in** (a day in = a day with at least one verified meal; decision 2026-12-12). Until the month's expenditure is recorded, the estimate uses the cost per student-day of the latest month that has one, and says so. Days are counted by the backend from `mess_ledger`; the website and the assistant only display the backend result. Estimates are labelled *ESTIMATE – not an invoice* with the mandated disclaimer, and when expenditure or attendance is missing the page says so instead of inventing a number.
4. After month end, **invoices** (`shared_cost` mode) are generated with the same days-based rule from that month's own expenditure only (once per student and month, immutable by database trigger). Corrections are signed, reasoned, audited **adjustments**. Payment tracking: challan → student submits the bank receipt reference → Mess Office verifies/rejects. No card/bank processing.
5. The PKR 15,000 **refundable security deposit** is a separate ledger (every student has it recorded as paid at admission). It is never prepaid credit and never auto-deducted for monthly bills. **Final clearance** nets unpaid dues against it only on request and administrator approval; refunds are marked returned only when actually returned.
Per-meal / per-day rate billing modes remain selectable by the Mess Office but are not the default. Mess-outs are informational absence declarations with no financial effect.

## Official GIKI knowledge base and course catalogue
`python -m app.knowledge refresh` (or **Admin → Academics → Official GIKI Data → Refresh**) crawls **only `giki.edu.pk`** (and its subdomains): robots.txt is honoured, requests are rate-limited with an identified user agent, every redirect hop is domain-checked, login/admin paths are refused, and a database CHECK constraint rejects any other host. Sources: the Student Handbook, the UG/Graduate prospectuses, the academic calendar and relevant pages linked from the academic/policy pages.
* **Ask GIKI (RAG)** — documents are chunked by section, embedded (Gemini `gemini-embedding-001`, 1536-d) into pgvector and searched with hybrid vector + full-text retrieval. Evidence is ranked by applicability (newest edition of a document series, undergraduate before graduate documents unless asked) and near-duplicate passages from other documents/editions are collapsed; curriculum, prerequisite and minor questions also use the rows imported from the Undergraduate Prospectus 2025. `app/knowledge/answer.py` then writes **one** concise answer with an inline link to the official document (opened at the cited page) - the website and the assistant share it. Links may only point at the evidence; if the model is unavailable an extractive answer from the best passage is shown instead; if the official documents do not answer, the system says so. Document/page/URL provenance stays in the API response (`passages`, `sources`). Refreshes replace a changed document's chunks atomically (no duplicates, no stale text). The older team-written policy rows are flagged `verified = false` and are never used.
* **Courses** — prospectus entries (code, title, credit hours, description, prerequisites, faculty) are validated and imported as **catalogue-only** courses with source URL/page/retrieval date. Existing courses are **never overwritten**; title/credit/prerequisite differences and ambiguous (“CS103 or consent…”) or unresolvable prerequisites become **review flags** for an administrator (apply official / dismiss). Prerequisites are only linked when the official text is an unambiguous code list that creates no cycle. Catalogue-only courses are visible and count for prerequisite checking, what-if planning and recommendations, but cannot be registered until an administrator schedules them.

## How the assistant works
`Student → chat → Central Orchestrator → (Course | Mess | Requisition) subagent → tool → app.services → PostgreSQL`
* The orchestrator classifies each message (Gemini, with a deterministic fallback), routes to one or several subagents and returns a single reply.
  Follow-ups keep context (per-user chat session + per-subagent ADK session).
* **Routing**: the orchestrator's routing prompt is *generated from the real tool registries* (scope, example requests, supported operations per subagent), and a deterministic evidence-weighted fallback is used if the model is unavailable — equipment/barcode/custody requests always go to the Requisition agent, bills/deposit to Mess, course codes to Course, and unclear requests trigger a clarification instead of a default guess.
* **Controlled tools only** (`app/agents/tools`): no SQL, no DB handle, no `user_id` parameter. Identity is bound server-side from the signed-in session
  (`app/agents/runtime.py`); the model cannot choose whose data it acts on. Other users' chat sessions and confirmations are unreachable.
* **Confirmation gate**: tools that change state only *stage* an action after a dry-run of the real rules. It executes only when the user replies
  “yes”/presses Confirm — handled deterministically, never by the model — then the outcome is read back from the database before success is reported.
* The backend remains the final authority: a refused rule (prerequisite, quota, notice period, approval chain, permission) is reported to the user, not worked around.
* If the model is rate-limited or unavailable the user is told so and nothing is changed — there is no simulated fallback data.
* Assistant actions are tagged `channel = assistant` in the audit log and show up immediately in the matching portal page.

## Agent Skills (`app/agents/skills/`)
Each specialized ADK subagent loads domain-scoped **Agent Skills** (`SKILL.md` packages with optional `references/` documents, following the `agentskills.io` specification) through Google ADK's native `SkillToolset` (`app/agents/skills_registry.py`):
* **Course subagent**: `course-registration-planner`, `ask-giki-policy-advisor`
* **Mess subagent**: `mess-billing-advisor`, `nutrition-allergen-guard`
* **Requisition subagent**: `campus-event-requisition`, `lab-equipment-and-sports-booking`

Skills are discoverable via `GET /api/orchestrator/skills`, inside the `/assistant` UI inspector, and through the MCP server.

## Model Context Protocol (MCP) Server (`app/mcp/`)
G-Cortex exposes a standards-compliant **MCP JSON-RPC 2.0** server (`2025-03-26` / `2024-11-05`) over both **Streamable HTTP** (`POST /api/mcp`, discovery at `GET /api/mcp/info`) and **stdio** (`python -m app.mcp --user-id 2024405`):
* **Tools (`tools/list`, `tools/call`)**: 50 authenticated tools dynamically generated from the live Course, Mess, Requisition, and Agent Skills registries — bound to the signed-in `Actor`, enforcing identical RBAC, dry-run confirmation gates, and `channel = mcp` audit logging.
* **Resources (`resources/list`, `resources/read`)**: Live `gcortex://` URIs for courses, daily mess menu/macros, bookable venues, sports facilities, the Agent Skills catalog, and the system architecture manifest.
* **Prompts (`prompts/list`, `prompts/get`)**: Reusable multi-step workflow prompts (`plan-semester-courses`, `audit-monthly-mess-bill`, `plan-society-event`, `verify-giki-policy`).

## Event-driven pipeline
Services write domain events in the same transaction as the change (outbox); after commit, idempotent handlers (`app/services/handlers.py`) run in their own
transactions, recorded in `event_handler_runs` so duplicates are impossible and failures are retried (admin **Audit & Events** page / background loop).
Examples: invoice generation → student notification; payment verification → invoice status; final requisition approval → venue booking + notifications; booking release → strike/suspension + notifications;
gate-pass sync is recorded for security reference; equipment damage → admin alert.

## Proposal coverage
| Proposal feature | Where |
|---|---|
| Prerequisite DAG evaluation | `courses.prerequisite_chain / check_prerequisites` (cycle-safe, admin edits rejected if circular) |
| Schedule conflict matrix | `courses.find_conflicts / timetable` (lecture/lecture, lecture/lab, lab/lab) |
| Interest-based elective recommendation | `courses.recommend_electives` (keyword relevance over course topics, eligibility-aware) |
| What-if degree/minor simulator | `courses.what_if` (single/combined minors, hypothetical courses, blockers, overlaps) |
| “Ask GIKI” RAG policy engine | `services/knowledge.py` — pgvector + full-text retrieval over official giki.edu.pk documents with citations |
| TOTP dynamic QR gatekeeping | `mess.generate_qr / verify_entry` — HMAC-SHA1 TOTP (30 s) on a per-meal QR issuance (`mess_qr_issuances`): regenerate while unscanned (old QR stops working), no new QR once the meal is recorded, single redemption, anti-passback |
| ~~Automated rebate ledgering~~ → monthly billing | `services/billing.py` (retired rebates; see *Mess billing*) |
| Gate-pass synchronisation | `POST /api/mess/gate-pass-sync` (gate controller key or Mess Office; informational) |
| Predictive demand forecasting | `mess.forecast` — weighted same-weekday moving average of real entries minus approved mess-outs |
| Nutritional macros & allergen shield | `mess.menu / meal_records / allergen_check` |
| Multi-tier approval chains | `requisitions.review_requisition` (Advisor → Student Affairs) |
| Sports reservations with fair-use quotas, no-show auto-release | `sports.book / auto_release` (+ background sweeper) |
| Lab equipment barcode custody | `equipment.*` with `equipment_custody_log` |
| NL venue recommender | `requisitions.recommend_venue` |
| Event-driven pipeline, centralized RBAC, unified reporting | `services/events.py`, `services/actor.py`, `services/reports.py` |

## Security notes
scrypt password hashing · server-side revocable sessions in HttpOnly SameSite=Strict cookies · lockout after repeated failures · backend RBAC on every operation
(`Actor` is built only from the session) · parameterised SQL only · origin/CSRF guard and security headers · row locks, advisory locks and exclusion constraints for
concurrency · append-only audit log (successes, denials and failures, with channel) · secrets only from the environment.

## Known limitations and external integrations
* **Gate/turnstile hardware** is not controlled. `POST /api/mess/verify-entry` and `/gate-pass-sync` are the REST integration points for an existing gate controller
  (authenticated by `X-Gate-Key`); until a real controller is connected, scans can be exercised from tests or the admin gate-pass form.
* **Fee payments**: no bank/card processing (out of scope per proposal). Challans are generated and receipt *references* are submitted and verified by the Mess Office; the challan has no bank account details because none are configured in the system, and receipt images are not uploaded.
* **Billing prerequisites**: mess rates and the deposit amount must be configured by the Mess Office before estimates/invoices/deposits can be calculated; nothing is assumed.
* **Official data coverage**: the importer only parses what is in the GIKI documents that are publicly reachable. The `/course/...` pages listed in the site's sitemap returned HTTP 404 to the polite crawler and were not worked around, so the course catalogue is imported from the official UG Prospectus 2021 PDF (course-description entries in the prospectus's standard layout; entries in other layouts, and faculties whose course lists are tables, are not parsed). The prospectus is from 2021 and the handbook from 2023-24 — the system cites the document and date so users can judge currency. Embedding generation is subject to the Gemini API rate limit; unembedded chunks fall back to full-text search and are back-filled on the next refresh.
* **Elective recommender / forecaster** are transparent heuristics/statistics, not trained ML models.
* **Email/SMS** notifications are not sent; notifications are in-app only.
* The assistant depends on the Gemini API (rate-limited on free tier). Chat session history is held in server memory (lost on restart); staged actions and the audit trail are persisted.
* Faculty accounts can use the advisor queue and forecast; the assistant's action tools are student-oriented (administrators perform administration through the portal).
* The visual UI was checked with headless-Chrome screenshots of every route for students, faculty and administrators on desktop (1366 px) and mobile (390 px); on narrow screens tables stack into labelled rows. It has not been through usability testing with real users.
* The login rate limiter is held in process memory (reset on restart, not shared between workers).

## Academic data: Undergraduate Prospectus 2025, degree plans and test data
* **Documents are versioned** (`knowledge_sources.series/version_label/published_at/superseded_by`): the 2025 prospectus (published 2026-01-06) supersedes the 2021 one, which stays stored but is excluded from current answers.
* `python -m app.knowledge refresh --no-courses --url <prospectus pdf>` stores the PDF text; `python -m app.knowledge import-curriculum` (or *Admin → Official GIKI Data → Degree programmes*) parses it with `app/knowledge/plan_parser.py` into `academic_programs`, `program_tracks` and `program_courses` (12 programmes, tracks for EE/Materials/ChemE, thrust-area lists, the official *Management for Engineers* minor). Three layers stay separate: the **catalogue** (`courses`, `catalog_only`), the **semester-wise curriculum** (`program_courses`) and real **term offerings** (`slot`, `capacity`, enrolments, never created by the import). The parser checks every semester against the credit total printed in the prospectus; rows it cannot read (e.g. a truncated code) are reported for review, not guessed. The import is idempotent, never overwrites hand-made courses (differences become review flags), keeps source URL/page/retrieval date, records superseded course sources, and flags ambiguous prerequisites such as `CE221/CS221`.
* **Academic records**: grades follow the official GIKI scale (A 4.00 … D+ 1.33, D 1.00, F 0.00; W/I/E/P not in the GPA). Repeats are separate attempts; all stay on the transcript and only the latest counts in the CGPA. Every history row carries `source`: `registrar` (entered through the portal), `seed` (team reference rows) or `synthetic` (generated test data); the record page says *not an official transcript* whenever non-registrar rows exist.
* **Venues and equipment** (`python -m app.cli seed-facilities`, also run by `app.seed_portal`): about 30 bookable venues with building, capacity, facilities, AV equipment, event types, opening hours, step-free access and rules. Official facts are used and cited (`data_source='official'`, e.g. A.H.A. Auditorium 535 seats and its Student Handbook rules); other details are estimates marked `synthetic`; lecture-hall names match the course timetable. The venue finder ranks by capacity fit, event type, requested facilities and accessibility, excludes venues that are too small, closed or already booked (suggesting the next free time), flags competing pending requests and spreads suggestions across buildings. Reservations must fall within a venue's opening hours. About 230 lab assets (FPGA boards, microcontrollers, Raspberry Pi, IC and LED packs, sensors, oscilloscopes, generators, meters, supplies, networking and RF gear) sit in the laboratories the 2025 prospectus lists; packs carry a quantity; search covers name, model, barcode, category, lab and description. Administrator edits are never overwritten by seeding.
* **Complete course details**: `python -m app.cli complete-catalogue` gives every course a description, instructor, lecture room and lab. Official descriptions are taken from the prospectus when the printed heading names the same course; otherwise a default is written from the course's own data (`description_source='generated'`): it names the subject's core topics (a topic table in `app/seed_catalogue.py` covers every generated lecture course), the owning department, credits, laboratory component, prerequisites and degree plans. Re-running the command refreshes generated texts only. Instructors are fictional (no official assignments exist; names found in official documents are never used), lecture rooms use plausible department room numbers and lab rooms use the laboratory names the 2025 prospectus lists per faculty; nobody and no room is double-booked (`staffing_source='synthetic'`). Values entered by the Academic Office are never replaced. Descriptions are read-only for students and faculty; only `academic`/`super` administrators can edit them (audited as `course.description_change`).
* **Test data (never official)**: `python -m app.cli init-demo-progress 2024405 2024668 2024662` gives the named test accounts a synthetic history for earlier semesters (realistic letter grades, `source='synthetic'`) and marks the current semester in progress; `python -m app.cli synthetic-grades …` regrades older pass markers. `python -m app.cli synthetic-offerings BSCS --semesters 3 5 7` offers those semesters with generated, clash-free timetables spread over the week (`offering_source='synthetic'`; instructors and rooms from complete-catalogue) and `--clear` withdraws them. Offerings and instructors entered by the Academic Office are never overwritten and count as confirmed. Real transcript rows are never changed.
* **Minors**: only minors with `status='official'` are offered by the planner/assistant; the three team-authored minors are `unverified` and labelled as such.
* Embeddings are back-filled with `python -m app.knowledge embed` when the Gemini quota allows; until then retrieval falls back to full-text search.
