# Security & validation — how the layers fit together

The system defends in depth: every rule is enforced as close to the data as possible (PostgreSQL),
and repeated earlier (API, UI) only to give faster, friendlier feedback. **No layer trusts the one in
front of it.**

```
 Browser (React)        FastAPI (api/)                                   PostgreSQL (db/)
 ─────────────────      ───────────────────────────────────────────     ─────────────────────────────────────────
 Zod schemas       →    Pydantic models (extra='forbid', regex,     →   ENUM types, NOT NULL, CHECK, UNIQUE, FK,
 (layer 1, UX only)     enums, Decimal/0.5 steps, model_validators)     triggers, SQL functions (P0001 + HINT)
                        upload checks (size, extension+magic bytes)      (layer 3, authoritative)
                        (layer 2)
 login form        →    bcrypt + JWT + require_roles() + lockout    →   app_api login → SET LOCAL ROLE role_<x>
                                                                         least-privilege GRANTs + RLS policies
                                                                         SECURITY DEFINER functions + audit_log
```

## 1. Validation layers

| layer | where | what it checks | on failure |
|---|---|---|---|
| 1. UI | React + Zod (frontend phase) | the same shapes as the API models, instantly, before sending | inline form message — never trusted by the server |
| 2. API | `api/app/schemas/*.py`, `api/app/uploads.py` | types; `EmailStr`; pincode `^[1-9][0-9]{5}$`, phone `^\+91[6-9][0-9]{9}$`, bar id; ENUMs identical to the DB (a test compares them with `pg_enum`); money `> 0` with 2 decimals; hours 0.5–24 in 0.5 steps; length limits; unknown fields rejected (`extra='forbid'`); cross-field rules with `model_validator` (period_end ≥ period_start, closing_date only with status Closed, Corporate clients have no last name, no duplicate phones); uploads ≤ 10 MB, `.pdf/.docx/.txt` **and** matching magic bytes, sanitised filename, extractable text | `422` (or 413 / 415) with `"source": "api"` and the offending `field` |
| 3. Database | `db/01_schema.sql`, `db/02_functions.sql`, `db/03_triggers.sql` | everything above again, plus every rule that needs data or "today": hearing after filing date and after the previous hearing, judge sits at the case's court, no hearing in the past, outcomes never overwritten, one Lead per case and Lead before Associate, note/time-entry author assigned to the case, doc type fits case type, invoice = Σ hours × rate with 18 % GST, no overlapping billing periods, Σ payments ≤ total, cash < ₹2,00,000, unique emails / bar ids / case numbers | `422` `business_rule_violation` (P0001 → message **and hint** from the DB), `check_violation`, `not_null_violation`, `409` `unique_violation` / `foreign_key_violation` — all with `"source": "database"` |

Why repeat the checks? Layer 2 gives precise, cheap errors and keeps garbage away from the database;
layer 3 is the only layer that sees **all** writers (API, psql, future jobs) and the **current data**,
so it is the one that guarantees integrity. Examples where only the database can decide:

| request | passes Pydantic? | stopped by |
|---|---|---|
| `POST /cases/4/hearings {"hearing_date":"2026-02-01", ...}` | yes (a valid date) | `schedule_hearing()`: *"must be after the filing date 2026-02-20"* |
| `POST /invoices/5/payments {"amount":"20000.00", ...}` | yes (positive, 2 dp) | `record_payment()` under `SELECT … FOR UPDATE`: *"Overpayment rejected…"* |
| `POST /cases/4/assignments {"role":"Lead", ...}` | yes | `assign_lawyer_to_case()` + partial unique index: *"already has a Lead"* |
| `PATCH /cases/7 {"status":"Closed","closing_date":"2020-01-01"}` | yes | `CHECK chk_case_closing_after_filing` → `check_violation` |
| upload a `FIR` to a Civil case | yes (valid enum, valid file) | trigger / `upload_document()`: *"A FIR cannot be attached to a Civil case"* |

Error shape (both layers):

```json
{"error": {"code": "business_rule_violation", "message": "Hearing date 2026-02-01 must be after the filing date 2026-02-20",
           "field": null, "source": "database", "hint": "hearing_date > filing_date."}}
```

## 2. Security layers

| layer | mechanism | file |
|---|---|---|
| Authentication | bcrypt password hashes (cost 12, passlib); constant-time path for unknown users (dummy hash); JWT HS256 with `sub, role, lawyer_id, client_id, exp = 60 min`; secret ≥ 32 chars from `.env` | `api/app/security.py`, `routers/auth.py` |
| Brute force | 5 failed logins → username locked 15 min (`429` + `Retry-After`); one generic *"Invalid credentials"* message; unknown usernames lock the same way (no enumeration) | `security.LoginLockout` |
| API authorisation | `require_roles(...)` on **every** route (401 without/expired token, 403 wrong role) | `api/app/deps.py` |
| DB identity | the API connects only as **app_api** (not owner, `NOSUPERUSER NOBYPASSRLS NOINHERIT`); `config.py` refuses to start as `postgres` | `api/app/config.py`, `db/04_security.sql` |
| Per-request context | `get_db`: `BEGIN; SELECT set_app_context(role, user_id, lawyer_id, client_id)` as the **first** statement, then the route's queries, then `COMMIT` — all in one transaction. `set_app_context` verifies the ids against `app_user` and does `SET LOCAL ROLE role_<role>`; settings are transaction-local, so a pooled connection carries nothing over | `deps.get_db`, `04_security.sql` |
| Least privilege | `app_api` has *no* table privileges by itself; group roles get only what they need (clients read-only, no `case_note` / `time_entry`; lawyers no DELETE, no `password_hash`; only admins delete; nobody writes `audit_log`) | `04_security.sql` |
| Row-Level Security | `ENABLE` + `FORCE` RLS on 13 tables: admin all rows; lawyer only assigned cases and their children; client only own client row, cases, documents, hearings, invoices, payments. Hidden rows look like "not found" → the API answers 404 | `04_security.sql` |
| Controlled writes | invoices and payments only through `SECURITY DEFINER` functions (`generate_invoice`, `record_payment`) with `SET search_path = public`, own role checks and a row lock | `02_functions.sql` |
| Document analysis writes | `nlp_analysis` and the analysis status columns are written only through `SECURITY DEFINER` functions (`start_document_analysis`, `save_nlp_analysis`, `fail_document_analysis`, `request_reanalysis`), which check in the database that the requesting user may write the case. Each run holds a claim token (UUID); a save or fail with a stale token raises P0001, so a reclaimed run cannot overwrite a newer one (decision 59) | `db/07_nlp_search.sql`, `nlp/jobs.py` |
| Semantic search | the embedding is a column on `document` (`db/08`), so it is read under the same RLS policies as the document row: `GET /search?mode=semantic` runs an ordinary `SELECT … ORDER BY embedding <=> query` in the caller's context and only ranks documents the caller can already see. Query text is embedded in the API process (local MiniLM model), not sent to an external service. Modes are `keyword` and `semantic` only (anything else → 422) | `api/app/routers/search.py`, `db/08_document_embeddings.sql`; `test_search.py::test_semantic_search_obeys_case_visibility`, `tests/db/security_demo.sql` S5 |
| Tamper evidence | audit trigger on cases, assignments, hearings, documents, invoices, payments, users (`changed_by` = app user id); `audit_log` append-only (UPDATE/DELETE/TRUNCATE blocked) | `03_triggers.sql` |
| Transport / browser | CORS only for `http://localhost:5173`; `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on API responses | `api/app/main.py` |
| Secrets & logs | passwords/hashes never returned (tests grep every response for `$2b$`); request bodies are not logged; unhandled DB errors are logged by SQLSTATE only and answered generically | `errors.py` |

## 3. Threats and where they are stopped

| threat | example attack | stopped by (first → last line) |
|---|---|---|
| **SQL injection** | `GET /search?q='; DROP TABLE legal_case; --`, `GET /cases?q=%' OR '1'='1` | every value is a bound parameter (psycopg `%s`), never formatted into SQL; dynamic column names come only from fixed whitelists; LIKE wildcards escaped; even a successful injection would run as `app_api` under RLS with no DDL rights. Tested in `test_search.py::test_search_input_is_parameterised` |
| **Broken access control** (IDOR) | lawyer requests `GET /cases/1` (not assigned); client requests `GET /invoices/<other client's>` | API role guard (403 for wrong role) → **RLS** hides the row → API returns 404. A forgotten `WHERE` in the API cannot leak data because the DB filters. `test_access.py` |
| **Privilege escalation** | forged JWT claiming `role=admin`; setting `app.role=admin` by hand; client calling `POST /invoices/{id}/payments` | JWT signature + `require_roles` → `set_app_context` checks the claim against `app_user` (forged combination → 401) → `app_role()` only honours a role the DB session really holds → no INSERT grant on `payment` for clients. `test_auth.py::test_token_with_wrong_role_ids_is_rejected`, `tests/db/security_demo.sql` S0b |
| **Tampering** | editing an invoice total, back-dating a payment, deleting audit rows, uploading `virus.exe` renamed `.pdf` | CHECKs (GST = 18 %, total = subtotal + GST), triggers (pay_date ≥ issue_date, Σ payments ≤ total), no UPDATE grant for non-admins, append-only `audit_log`, magic-byte check on uploads |
| **Brute force** | password spraying on `/auth/login` | lockout after 5 failures (429), bcrypt cost 12, generic error; `test_auth.py::test_lockout_after_five_failures` |
| **Information disclosure** | user enumeration via login errors; stack traces with SQL | identical message/timing for unknown user vs wrong password; uniform error JSON; DB internals only as the DB's own MESSAGE/HINT for business rules |
| **Cross-client leak through search** | a client runs a semantic search hoping a nearby vector from another client's document ranks first | the ranking query runs under RLS, so other clients' documents are never candidates; snippets are HTML-escaped in the browser (`safeSnippet`) before only `<mark>` is re-enabled. `test_search.py::test_semantic_search_obeys_case_visibility`, `security_demo.sql` S5 |
| **Path traversal** | upload named `../../etc/passwd notes.txt` | filename sanitised to `passwd_notes.txt`; files are never written to disk by the API |
| **Oversized / malformed upload** | 50 MB file, zip bomb renamed `.docx` | streamed read stops at 10 MB (413); docx must be a zip containing `word/document.xml`; pdf must start `%PDF-` |
