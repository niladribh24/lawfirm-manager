# ER model → relational schema

How every entity, relationship and attribute of the ER model maps to `db/01_schema.sql`.
Cardinalities are written (min..max) from the first entity's side.

## Entities

| ER entity | kind | table | key | notes |
|---|---|---|---|---|
| Client | strong | `client` | `client_id` (identity); CK `email` | Individual or Corporate (`client_type` ENUM) |
| Lawyer | strong | `lawyer` | `lawyer_id`; CK `bar_id`, `email` | |
| Court | strong | `court` | `court_id`; CK `(court_name, city)` | `court_type` ENUM |
| Judge | strong | `judge` | `judge_id` | |
| Case | strong | `legal_case` | `case_id`; CK `court_case_no` | named `legal_case` because CASE is reserved |
| Party | strong | `party` | `party_id` | litigants, the State, witnesses |
| Hearing | **weak** (owner Case) | `hearing` | `(case_id, hearing_no)` | partial key `hearing_no`; ON DELETE CASCADE from case |
| Document | strong | `document` | `doc_id`; CK `file_path` | D6 metadata + D7 text (`content_text`) |
| NLP Analysis | **weak** (owner Document) | `nlp_analysis` | `(doc_id, analysis_no)` | one row per model run; D8 |
| Case Note | strong | `case_note` | `note_id` | |
| Time Entry | strong | `time_entry` | `entry_id` | billable hours (DFD flow into 7.0) |
| Invoice | strong | `invoice` | `invoice_id`; CK `(case_id, period_start)` | |
| Payment | **weak** (owner Invoice) | `payment` | `(invoice_id, payment_no)` | partial key `payment_no`; RESTRICT (financial record) |
| App User | strong | `app_user` | `user_id`; CK `username` | login accounts for the three actors |
| Audit Log | strong | `audit_log` | `audit_id` (BIGSERIAL) | written only by triggers |

## Relationships

| ER relationship | entities (cardinality) | realised as | ON DELETE |
|---|---|---|---|
| *files* | Client (0..N) — Case (1..1) | `legal_case.client_id` FK | RESTRICT |
| *is listed at* | Court (0..N) — Case (1..1) | `legal_case.court_id` FK | RESTRICT |
| *sits at* | Court (1..N) — Judge (1..1) | `judge.court_id` FK | RESTRICT |
| *assigned to* (role, assigned_date) | Lawyer (0..N) — Case (1..N) — **M:N** | junction `case_assignment(case_id, lawyer_id, role, assigned_date)`; one Lead per case = partial unique index | CASCADE (both sides) |
| *party to* (party_role, engagement_date) | Party (1..N) — Case (2..N) — **M:N** | junction `case_party(case_id, party_id, party_role, engagement_date)` | CASCADE (both sides) |
| *supervises* (recursive) | Lawyer (0..N) — Lawyer (0..1) | `lawyer.supervisor_id` FK → `lawyer`; NULL = senior partner | RESTRICT |
| *has hearing* (identifying) | Case (0..N) — Hearing (1..1) | `hearing.case_id` part of PK | CASCADE |
| *presides* | Judge (0..N) — Hearing (1..1) | `hearing.judge_id` FK; judge must sit at the case's court (trigger) | RESTRICT |
| *contains* | Case (0..N) — Document (1..1) | `document.case_id` FK | RESTRICT |
| *produces* (orders / judgments) | Hearing (0..N) — Document (0..1) | `document(case_id, hearing_no)` composite FK → `hearing`; NOT NULL iff doc_type ∈ {Order, Judgment} | RESTRICT |
| *analysed by* (identifying) | Document (0..N) — NLP Analysis (1..1) | `nlp_analysis.doc_id` part of PK | CASCADE |
| *writes* | Lawyer (0..N) — Case Note (1..1) | `case_note.lawyer_id` FK; must be assigned to the case (trigger) | RESTRICT |
| *about* | Case (0..N) — Case Note (1..1) | `case_note.case_id` FK | CASCADE |
| *logs* | Lawyer (0..N) — Time Entry (1..1) | `time_entry.lawyer_id` FK; must be assigned (trigger) | RESTRICT |
| *billed against* | Case (0..N) — Time Entry (1..1) | `time_entry.case_id` FK | RESTRICT |
| *billed to* | Case (0..N) — Invoice (1..1) | `invoice.case_id` FK | RESTRICT |
| *addressed to* | Client (0..N) — Invoice (1..1) | `invoice.client_id` FK (= case's client, trigger) | RESTRICT |
| *settles* (identifying) | Invoice (0..N) — Payment (1..1) | `payment.invoice_id` part of PK | RESTRICT |
| *has account* | Lawyer (0..1) — App User (0..1) | `app_user.lawyer_id` UNIQUE FK | RESTRICT |
| *has account* | Client (0..1) — App User (0..1) | `app_user.client_id` UNIQUE FK | RESTRICT |
| *phone of* (multivalued attr.) | Client (1..3) | table `client_phone(client_id, phone)` | CASCADE |
| *specialization of* (multivalued attr.) | Lawyer (1..3) | table `lawyer_specialization(lawyer_id, specialization)` | CASCADE |

## Attributes

| entity | ER attribute | type in ER | column(s) | domain / constraint |
|---|---|---|---|---|
| Client | client_id | key | `client.client_id` | identity |
| Client | name | **composite** | `fname`, `lname` | lname NULL ⇔ Corporate (CHECK) |
| Client | email | simple, unique | `email` | regex CHECK, UNIQUE |
| Client | client_type | simple | `client_type` | ENUM client_type |
| Client | address | **composite** | `street`, `city`, `pincode` | pincode `^[1-9][0-9]{5}$` |
| Client | phone | **multivalued** | `client_phone.phone` | `^\+91[6-9][0-9]{9}$` |
| Client | reg_date | simple | `reg_date` | DATE |
| Lawyer | bar_id | simple, unique | `lawyer.bar_id` | `^[A-Z]{2,3}/[0-9]{3,5}/[0-9]{4}$`, year = enrollment year |
| Lawyer | name | **composite** | `fname`, `lname` | |
| Lawyer | email, phone | simple | `email`, `phone` | regex CHECKs |
| Lawyer | enrollment_date | simple | `enrollment_date` | supervisor enrolled earlier (trigger) |
| Lawyer | experience_yrs | **derived** | `v_lawyer.experience_yrs` | from enrollment_date — not stored |
| Lawyer | hourly_rate | simple | `hourly_rate` | NUMERIC(8,2) > 0 |
| Lawyer | specialization | **multivalued** | `lawyer_specialization.specialization` | ENUM specialization |
| Court | court_name, court_type, city, state | simple | `court.*` | ENUM court_type |
| Judge | name, designation, appointed_on | simple | `judge.*` | appointed_on ≤ today (trigger) |
| Case | court_case_no, title | simple | `legal_case.*` | court_case_no UNIQUE |
| Case | case_type, status, priority | simple | `legal_case.*` | ENUMs case_type, case_status, priority |
| Case | filing_date, closing_date | simple | `legal_case.*` | closing ≥ filing; closing NOT NULL ⇔ Closed |
| Case | duration_days | **derived** | `v_case.duration_days` | not stored |
| Party | name, party_type, contact | simple | `party.*` | ENUM party_type |
| Hearing | hearing_no | partial key | `hearing.hearing_no` | > 0, assigned by `schedule_hearing()` |
| Hearing | hearing_date, purpose, outcome, next_date | simple | `hearing.*` | ENUMs hearing_purpose / hearing_outcome; date order (trigger) |
| Document | title, doc_type, file_format, upload_date, file_path, analysis_status | simple | `document.*` | ENUMs doc_type, file_format, analysis_status |
| Document | content | simple (large) | `document.content_text` | NOT NULL (D7) |
| Document | file_name, file_size_bytes | simple | `document.*` | size ≥ 0 |
| Document | search vector | **derived (stored)** | `document.search_vector` | GENERATED ALWAYS … STORED |
| NLP Analysis | analysis_no | partial key | `nlp_analysis.analysis_no` | > 0 |
| NLP Analysis | model_version, analyzed_on, summary, predicted_type, urgency_flag, confidence | simple | `nlp_analysis.*` | confidence 0..1 |
| NLP Analysis | entities, key_clauses, citations | semi-structured | JSONB columns | |
| Case Note | note_type, content, created_on | simple | `case_note.*` | ENUM note_type |
| Time Entry | work_date, hours, description | simple | `time_entry.*` | hours 0.5..24, step 0.5 |
| Invoice | period, issue_date, due_date | simple | `period_start`, `period_end`, `issue_date`, `due_date` | due = issue + 30 |
| Invoice | subtotal, gst_amount, total_amount | simple (snapshot) | `invoice.*` | gst = 18 %, total = subtotal + gst |
| Invoice | status | simple (maintained) | `invoice.status` | ENUM invoice_status, refreshed by trigger |
| Invoice | outstanding, days_overdue | **derived** | `v_overdue_invoices` | not stored |
| Payment | payment_no | partial key | `payment.payment_no` | > 0 |
| Payment | amount, pay_date, mode | simple | `payment.*` | amount > 0; Σ ≤ invoice total (trigger) |
| App User | username, password_hash, role | simple | `app_user.*` | bcrypt CHECK; role ↔ FK CHECK |
| Assignment | role, assigned_date | relationship attributes | `case_assignment.*` | ENUM assignment_role |
| Party-to-case | party_role, engagement_date | relationship attributes | `case_party.*` | ENUM party_role |
| (all main tables) | created_at, updated_at | bookkeeping | TIMESTAMPTZ | updated_at maintained by trigger |
