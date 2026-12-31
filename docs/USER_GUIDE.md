# Legal Case Management System: User Guide

This guide is for teammates and for the evaluator. It explains what the system does, how to run it on
Windows, who can do what, and how to walk through every main feature. The same text is shown inside
the app on the **Help** page (`/help`), which you can open before signing in.

All people, companies, cases and passwords in the demo data are synthetic.

## What the system does

The Legal Case Management System keeps a legal practice's work in one PostgreSQL database:

* **Clients**: individuals and companies, with addresses and up to three phone numbers.
* **Cases**: court case number, court, type (Civil, Criminal, Property, Family), status, priority, filing
  and closing dates, the parties involved, and the lawyers assigned (exactly one **Lead**, any number of
  **Associates**).
* **Hearings**: a numbered timeline per case with date, purpose, judge and outcome. A final outcome
  (for example *Decreed* or *Acquitted*) closes the case automatically.
* **Documents**: pdf, docx and txt uploads. The text is extracted and indexed, so any clause can be found
  with full-text search, with the matching words highlighted.
* **Internal notes**: research, client meetings, strategy and court updates. Clients never see them.
* **Billing**: lawyers log billable hours, an admin raises a GST invoice for a period, and payments are
  recorded against it. Invoice status (Unpaid, Partially Paid, Paid, Overdue) is kept up to date by the
  database.
* **Dashboard and audit log**: per-role summary numbers and charts, and an append-only record of every
  change, showing who made it and the before and after values.

Three kinds of user sign in: **admin** (office staff), **lawyer** and **client**. Each sees only what
they are allowed to see, and the database itself enforces this.

## Architecture

The browser talks only to the API, and the API talks only to the database. Each layer validates input
and checks permissions on its own, so a mistake in one layer is caught by the next.

```mermaid
flowchart LR
  B["React web app<br/>(Vite, :5173)<br/>Zod validation"] -- "/api/* JSON + JWT" --> A["FastAPI<br/>(:8000)<br/>Pydantic, bcrypt, JWT, roles"]
  A -- "one transaction per request<br/>set_app_context()" --> P[("PostgreSQL<br/>(:5433)<br/>constraints, triggers,<br/>functions, RLS")]
```

The tables, grouped by the data stores (D1 to D9) of the data-flow diagram:

```mermaid
flowchart TB
  subgraph D1["D1 Clients"]
    client --- client_phone
  end
  subgraph D2["D2 Cases & Notes"]
    legal_case --- case_assignment
    legal_case --- case_party --- party
    legal_case --- case_note
  end
  subgraph D3["D3 Lawyers"]
    lawyer --- lawyer_specialization
  end
  subgraph D4["D4 Hearings"]
    hearing
  end
  subgraph D5["D5 Courts & Judges"]
    court --- judge
  end
  subgraph D67["D6/D7 Documents (metadata + full text)"]
    document
  end
  subgraph D8["D8 NLP Insights"]
    nlp_analysis
  end
  subgraph D9["D9 Invoices & Payments"]
    time_entry
    invoice --- payment
  end
  client --> legal_case
  court --> legal_case
  lawyer --> case_assignment
  legal_case --> hearing
  judge --> hearing
  legal_case --> document --> nlp_analysis
  legal_case --> time_entry
  legal_case --> invoice
  app_user -. "login for" .-> client
  app_user -. "login for" .-> lawyer
  audit_log
```

| data store | tables | notes |
|---|---|---|
| D1 Clients | `client`, `client_phone` | phone numbers are a multivalued attribute in their own table |
| D2 Cases & Notes | `legal_case`, `case_assignment`, `case_party`, `party`, `case_note` | one Lead per case (partial unique index) |
| D3 Lawyers | `lawyer`, `lawyer_specialization` | optional supervisor (self-reference) |
| D4 Hearings | `hearing` | weak entity: key `(case_id, hearing_no)` |
| D5 Courts & Judges | `court`, `judge` | a judge sits at one court |
| D6/D7 Documents | `document` | metadata plus `content_text`, a generated `tsvector` and a GIN index |
| D8 NLP Insights | `nlp_analysis` | one row per analysis run of a document (parties, dates, provisions, citations, clauses, case type, deadlines); shown in the Documents tab and the Dashboard's Urgent deadlines card |
| D9 Invoices & Payments | `time_entry`, `invoice`, `payment` | payment is a weak entity of invoice |
| (security) | `app_user`, `audit_log` | logins and the append-only change log |

## How to run it on Windows

You need Git for Windows (for **Git Bash**), MSYS2 (for `make`), Python 3.11, Node.js 20 or later, and the
PostgreSQL 16+ binaries (the EDB installer is fine; its Windows service is not used). Docker is optional.

Open **PowerShell** (or cmd) in the `legal-cms` folder, **not Git Bash**: `make` comes from MSYS2, and
MSYS2 programs started from Git Bash lose most environment variables, so `make seed-full` fails. Put MSYS2
in front of PATH first (if it comes last, `bash` can resolve to WSL and the recipes run inside Linux):
PowerShell `$env:Path = "C:\msys64\usr\bin;" + $env:Path`, cmd `set PATH=C:\msys64\usr\bin;%PATH%`.
See the README ("Run make from PowerShell or cmd") for a permanent setting.

```bash
py -3.11 -m venv .venv                 # once
make venv                              # once: Python packages for the data generator and the API
make up                                # start a private PostgreSQL cluster (./.pgdata, localhost:5433)
make reset                             # create the schema: db/01_schema.sql ... db/08_document_embeddings.sql
make seed-full                         # generate + load the synthetic data, then analyse every document (about 60 s)
make dev                               # API on :8000 and web app on :5173 together; Ctrl+C stops both
make logins                            # optional: write docs/LOGINS.md with every demo login
```

| what | URL |
|---|---|
| Web app | http://localhost:5173 |
| Help (this guide, no sign-in needed) | http://localhost:5173/help |
| Client sign-up | http://localhost:5173/signup |
| API documentation (Swagger) | http://localhost:8000/docs |
| API health check | http://localhost:8000/health |

`make api` and `make web` start the two servers separately, with automatic reload while you edit code.
`make down` stops the database. "Today" in the demo data is fixed at **30 Nov 2026**, so statuses such as
*Overdue* and "hearings in the next 7 days" always match the data.

## Roles and permissions

A ✓ means the action is allowed. "Own" means only cases the lawyer is assigned to, or only the client's
own cases. The web app hides what you cannot use, but the API and the database check everything again.

| feature | admin | lawyer | client |
|---|---|---|---|
| Sign in / sign out | ✓ | ✓ | ✓ |
| Create an account at `/signup` | | | ✓ (self-service) |
| Dashboard (numbers for what you can see) | ✓ all | ✓ own | ✓ own |
| Caseload and revenue charts | ✓ | ✓ | |
| List and open cases | ✓ all | ✓ own | ✓ own |
| Open a new case | ✓ | | |
| Change case status or priority | ✓ | ✓ own | |
| Assign a lawyer to a case | ✓ | | |
| View hearings | ✓ | ✓ own | ✓ own |
| Schedule a hearing | ✓ | ✓ own | |
| Record a hearing outcome | | ✓ own | |
| View and download documents | ✓ | ✓ own | ✓ own |
| Upload a document | ✓ | ✓ own | |
| Read internal notes | ✓ | ✓ own | never |
| Write internal notes | | ✓ own | |
| View time entries | ✓ | ✓ own | never |
| Log billable hours | | ✓ own | |
| View invoices and payments | ✓ all | ✓ own | ✓ own |
| Generate an invoice | ✓ | | |
| Record a payment | ✓ | | |
| Clients page | ✓ all (create, edit) | ✓ read-only, clients of own cases | |
| Full-text search | ✓ all | ✓ own | ✓ own |
| Users page (create lawyers and admins, reset passwords, enable or disable) | ✓ | | |
| Audit log | ✓ | | |
| Help page | ✓ | ✓ | ✓ (also signed out) |

## Signing up and how accounts are created

* **Clients register themselves** at **/signup** (the *Create an account* link on the sign-in page). The
  form asks for client type, name, email, one mobile number, address, a username and a password. One
  database function, `register_client()`, creates the client record, the phone number and the login
  together, and the new client is signed in straight away. A new client has no cases until an admin
  opens one for them. Sign-up is limited to 5 per IP address per 10 minutes.
* **Lawyers and admins are never self-registered.** An admin creates them on the **Users** page:
  * *New lawyer* creates the lawyer record (bar id, enrollment date, hourly rate, optional supervisor,
    1 to 3 specializations) and the login in one step (`admin_create_lawyer()`).
  * *New admin* creates another admin login (`admin_create_admin()`).
* On the Users page an admin can also **reset a password** and **disable or enable** an account. A disabled
  user cannot sign in, and a token they already hold stops working on the next request. An admin cannot
  disable themselves or the last active admin.
* An admin can also add a client record on the **Clients** page (for walk-in clients). That record has no
  login.
* Passwords need at least 10 characters with an upper-case letter, a lower-case letter, a digit and a symbol.

The demo logins are listed in [`docs/LOGINS.md`](LOGINS.md) (generated by `make logins`).

## Step-by-step walkthroughs

The examples continue from one another. Use one browser window (or private window) per user, because the
sign-in is kept per tab. Ids such as client and case numbers depend on what was created before, so read
them from the screen (toasts and tables show them) instead of typing them from this guide.

### 1. Register a client

*Self-service:* sign out, click **Create an account**, choose *Individual*, enter `Asha` / `Deshpande`,
`asha.deshpande@example.com`, `+919845011122`, `No. 12, 4th Cross, Malleshwaram`, `Bengaluru`, `560003`,
username `asha.deshpande` and a strong password. You are signed in as the new client, with no cases yet.

*By an admin:* **Clients → New client**, fill in the same fields, **Register client**. A toast shows the new
client number. Typing pincode `56003` shows a browser error before anything is sent.

### 2. Create a case

As **admin**: **Cases → New case**. Pick the client (the list shows names with their numbers), the court
*City Civil and Sessions Court, Bengaluru*, case number `O.S. 5555/2026`, title
`Asha Deshpande vs Sunrise Builders Pvt. Ltd.`, type *Property*, priority *High*, then **Create case**. The case
page opens with status *Open* and today's filing date.

### 3. Assign a lawyer

On the case **Overview** tab click **Assign lawyer**, choose a lawyer and the role **Lead** (a case needs a Lead
before any Associate). The window shows the case priority and lists only lawyers specialised in the case's type,
fewest active cases first, with their experience, active cases (and how many are high or urgent) and win rate.
The win rate covers closed cases decided for or against the firm's client; *Disposed* cases have no winner and
are left out. The lawyer now sees the case in their own Cases list.

### 4. Schedule a hearing and record an outcome

As the assigned **lawyer** (or an admin): **Hearings → Schedule hearing**, pick a date after the filing date
and after the previous hearing, a purpose and a judge of the case's court. The timeline shows it as
*Scheduled*. Once the hearing date has been reached, the lawyer clicks **Record outcome** and picks, for
example, *Adjourned*. A final outcome (*Disposed*, *Dismissed*, *Decreed*, *Acquitted*, *Convicted*) is only
allowed on the last hearing and closes the case. *Acquitted* and *Convicted* are only for Criminal cases.

### 5. Upload a document and search it

As the **lawyer**: **Documents**, drag `docs/demo_files/legal_notice_sunrise.txt` onto the upload panel (or
click to browse), choose type **Legal Notice**, **Upload**. A toast reports how many characters were
extracted. Click the row to read the text in the side panel, or download it as .txt.

Then open **Search** (or use the search box in the top bar) and type `encroachment compound wall`. The
result card shows the document with the matching words highlighted. Click it to go to the case's
Documents tab. Quotes search for a phrase and `-word` excludes a word.

### 6. Log time

As the **lawyer**: **Billing → Log billable hours**, `3.5` hours, description
`Drafting legal notice and plaint`, **Log time**. The entry appears in *Time entries* with the lawyer's
hourly rate and the amount.

### 7. Raise an invoice

As **admin**: same case, **Billing → Generate invoice**. The period defaults to the first of this month up to
today. **Generate invoice** adds up hours × rate for the period, adds 18% GST, sets the due date to 30 days
after issue and opens the new invoice in a side panel.

### 8. Record a payment

In the invoice panel (or **Billing → Open** on any invoice) enter an amount, a mode (UPI, NEFT, Cheque,
Card, Cash) and **Record payment**. The status becomes *Partially Paid* or *Paid* and the outstanding amount
is shown. An amount larger than the outstanding balance, or a cash payment of ₹2,00,000 or more, is rejected.

### 9. Read the dashboard and the audit log

**Dashboard** shows open cases, hearings in the next 7 days, overdue invoices and the amount billed and
collected, all counted only over what you are allowed to see. Admins and lawyers also see the caseload and
revenue charts, and every role sees the upcoming hearings and overdue invoices.

As **admin**, **Audit log** lists every insert, update and delete made through the app, newest first. Filter
by table or operation, then click a row: a side panel shows who made the change and the before and after
values of each changed field (or the raw JSON). The seed load is not audited, so the log starts empty
after `make seed`; `make seed-full` then adds one entry per analysis status change that `make nlp-run` made
(Pending -> Processing -> Done, recorded as the `NLP_RUN_AS` admin, `admin.office` by default).

## How validation works

Every input is checked three times. The browser gives fast feedback, the API rejects anything malformed,
and the database has the final word because only it knows the current data. Each error message in the app
carries a **caught by** badge that names the layer which rejected it. The **Validation demo** switch on
each form turns the browser checks off, so you can watch the API or the database catch the same input.

| layer | technology | example |
|---|---|---|
| 1. Browser | Zod schemas in `web/src/lib/schemas.ts` | Logging `0.3` hours: "Hours must be in steps of 0.5" (*caught by: Browser · Zod*) |
| 2. API | Pydantic models in `api/app/schemas/` | The same `0.3` with the validation demo on: rejected with 422 (*caught by: API · Pydantic*) |
| 3a. Database constraint | `CHECK`, `UNIQUE`, `FOREIGN KEY`, ENUM types | Closing a case with a closing date before its filing date: `chk_case_closing_after_filing` |
| 3b. Database trigger | `trg_hearing_validate` and others in `db/03_triggers.sql` | A hearing dated before the case was filed: "Hearing date … must be after the filing date …" |
| 3c. Database function | `record_payment()` in `db/02_functions.sql` | Paying ₹20,000 on an invoice with ₹16,520 outstanding: "Overpayment rejected …" with a hint |

The overpayment example shows why the last layer matters. Pydantic can check that an amount is a positive
number, but only `record_payment()` knows the balance. It reads the balance while holding a row lock
(`SELECT … FOR UPDATE`), so two payments made at the same moment cannot both slip through.

## How security works

* **Passwords** are hashed with **bcrypt** in the API; the database only ever stores the hash, and a
  `CHECK` constraint rejects anything that is not a bcrypt hash. After 5 wrong passwords a username is
  locked for 15 minutes.
* **JWT**: after sign-in the browser gets a signed token (HS256, valid 60 minutes) holding the user id, role
  and linked lawyer or client id. It is kept in the tab's `sessionStorage` and sent with every API call.
* **Role checks in the API**: each endpoint declares which roles may call it (`require_roles`) and answers
  403 otherwise. Cases you may not see answer 404, so their existence is not revealed.
* **Database roles**: the API connects as `app_api`, which on its own has no table privileges at all. At the
  start of every request `set_app_context()` checks the token's claims against `app_user` (including
  `is_active`) and switches to exactly one of `role_admin`, `role_lawyer` or `role_client`, each with
  least-privilege grants (for example, `role_client` has no privilege on `case_note` or `time_entry`).
* **Row-level security (RLS)** on 13 tables filters rows by the signed-in user: a lawyer only gets rows of
  cases they are assigned to, a client only their own. The API runs the same SQL for everyone; the
  database decides which rows come back.
* **SECURITY DEFINER functions** such as `generate_invoice()`, `record_payment()`, `register_client()` and the
  admin account functions run with the owner's rights but do their own permission checks first, with a
  fixed `search_path`. This lets them do exactly one well-defined job without granting broad privileges.
* **Audit log**: triggers record every insert, update and delete on the main tables with the acting user
  and the old and new values. Password hashes are redacted and document text is replaced by its length.
  The `audit_log` table rejects UPDATE, DELETE and TRUNCATE, even from admins.
* Uploaded document text is always displayed as plain text, and search snippets are escaped before only the
  highlight tags are allowed back, so an uploaded file cannot inject HTML.

## Resetting demo data

| situation | command |
|---|---|
| Undo everything done in the app and get the original data and ids back | `make seed-full` (`make seed` alone leaves the documents Pending) |
| The schema itself changed (files in `db/`) | `make reset && make seed-full` |
| Database files are broken | `make down`, delete `.pgdata`, then `make up && make reset && make seed-full` |

`make seed` empties every table except `audit_log`, reloads the generated data and resets all id sequences.
Sign in again afterwards. Run `make logins` again if you want `docs/LOGINS.md` to reflect the reloaded data.

## Troubleshooting

| problem | what to do |
|---|---|
| **"Port 5173 / 8000 is already in use"** | Another copy is still running. Find it with `netstat -ano \| grep :8000` and stop it with `taskkill //F //PID <pid>` (two slashes in Git Bash), then start again. |
| **Red banner "Cannot reach the API"** | Start the API (`make dev` or `make api`) and check http://localhost:8000/health. If health says the database is unavailable, run `make up`. |
| **API not reloading** (a new endpoint answers 404, or old behaviour persists) | `make dev` runs the API without reload. Stop it with Ctrl+C and start it again, or use `make api` while editing code. On Windows uvicorn's reloader occasionally misses a change; restarting fixes it. |
| **Ids drifting after tests** (new records get unexpected numbers) | The API tests roll their changes back, but PostgreSQL sequences do not roll back, so new ids skip ahead. Run `make seed-full` after `make api-test` before a demo. |
| **Login lockout** ("Too many failed login attempts") | After 5 failures a username is locked for 15 minutes. The lock is kept in the API's memory, so restarting the API clears it; or sign in as another user. |
| Signed out unexpectedly | The token expired after 60 minutes, or the API restarted with a new secret. Sign in again. |
| "Too many sign-ups from this address" | The sign-up limit is 5 per 10 minutes per IP; wait, or restart the API. |
| `make` not found | Use `/c/msys64/usr/bin/make.exe`, or add `C:\msys64\usr\bin` to PATH. |
