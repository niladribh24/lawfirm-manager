# Lab demo script (12 minutes, three presenters)

| part | presenter | time | topic |
|---|---|---|---|
| 1 | Person A | 3 min | Normalization |
| 2 | Person B | 3½ min | Security & validation |
| 3 | Person C | 3½ min | Partial output: the app end to end |
| 4 | Person C | 2 min | Document insights and semantic search |

## 0. Before the demo (5 minutes earlier)

**PowerShell or cmd** (not Git Bash, see README "Run make from PowerShell or cmd"), in `legal-cms/`,
with `C:\msys64\usr\bin` at the front of PATH:

```bash
make up
make reset
make seed-full      # fresh data, every document analysed and indexed
make logins         # docs/LOGINS.md lists every demo login (not in git)
make dev            # API :8000 + web :5173 (or `make api` and `make web` in two terminals)
```

Records created during the demo (Asha's account, her case, the new invoice) get whatever id the database
hands out next. The steps below find them **by name or case number** and read the id from the toast, the
panel title or the address bar, so nothing depends on a particular number.

Open three things: **http://localhost:5173** (app), **http://localhost:8000/docs** (Swagger), and a second Git
Bash window for `make psql` / `make demo-*`. Use one browser profile per role (or a private window), because
the token is per tab (sessionStorage).

> If you ran `make api-test` after seeding, run `make seed-full` again. Its rolled-back transactions still advance
> the id sequences, so new records would get higher ids than usual (everything still works, only the numbers
> differ).

---

## 1. Normalization — Person A (3 min)

| step | do | expected |
|---|---|---|
| 1.1 | Open `docs/normalization.md` §1 (CaseSheet). | Case 1 "State of Karnataka vs Mohini Buch": three phones, two lawyers, five hearings, an invoice with two payments, all on one sheet. |
| 1.2 | Talk through §1.2 anomalies with the real data. | **Insert:** a new lawyer with no case cannot be stored. **Update:** raising Faras Shetty's rate means editing 12 case sheets. **Delete:** deleting a case loses its invoices and payments. |
| 1.3 | §2–§4: 1NF → 2NF → 3NF. | 1NF splits the repeating groups. 2NF removes `lawyer_id → rate` and `invoice_id → total`. 3NF removes `case → client → address` and `hearing → judge → court`. |
| 1.4 | §5.2 BCNF trap, then the §6 summary table. | `Bench(case, court, judge)` is 3NF but not BCNF (`judge → court`). We decompose, accept losing that dependency, and enforce it with a trigger. Every relation is BCNF except `invoice` (2NF, deliberate, guarded by CHECKs, see §8). |
| 1.5 | `make psql`, then `\d legal_case` and `\d hearing`. | `legal_case`: PK `case_id`, UNIQUE `court_case_no`, FKs to client/court, `chk_case_closing_after_filing`, triggers `trg_legal_case_*`. `hearing`: composite PK `(case_id, hearing_no)` (weak entity), `ON DELETE CASCADE`, `chk_hearing_next_after_date`, `trg_hearing_validate`. Quit with `\q`. |
| 1.6 | `make demo-validation` | Scrolls through `TEST n: … -> REJECTED: …` lines, ending with a summary of 59 invalid CSV rows all rejected, 49 procedure checks (30 rejected + 19 ok), 12 trigger checks (7 + 5), 0 unexpected, then `VALIDATION DEMO PASSED: all 120 checks behaved as expected (rolling back - database unchanged)`. |

Fallback: if `make psql` misbehaves, run
`PGPASSWORD=change_me_owner "/c/Program Files/PostgreSQL/18/bin/psql" -h localhost -p 5433 -U postgres -d legal_cms`.
If the demo errors with "connection refused", run `make up` first.

---

## 2. Security & validation — Person B (3½ min)

### 2.1 Same page, three users (Row-Level Security)

Log in (quick-fill buttons on the login page; passwords in `docs/LOGINS.md`, from `make logins`) and open **Dashboard**, then **Cases**:

| user | dashboard stat cards | Cases page total |
|---|---|---|
| admin `admin.office` | 70 open cases · 7 hearings in 7 days · 37 overdue (₹21,24,665) · billed ₹1,12,43,925 | 100 |
| lawyer `adv.chakradhar.rai` | 11 open · 2 hearings · 5 overdue (₹1,78,860) · billed ₹11,51,385 | 19 |
| client `sachin.angadi` | 0 open · 0 hearings · 1 overdue (₹16,520) · billed to you ₹42,480 | 1 (M.C. 995/2023) |

Point out: the API code runs the **same SQL** for all three users. Only the database's RLS policies differ.
The client gets no "caseload" or "revenue" charts, and the nav shows only Dashboard, Cases, Search and Help.

### 2.2 Blocked access

| step | do | expected |
|---|---|---|
| 2.2a | As the **lawyer**, type `http://localhost:5173/cases/1` in the address bar. | "Case not found … or you are not allowed to see it" (API 404, the row is hidden by RLS). `/cases/4` opens normally. |
| 2.2b | As the **client**, open `http://localhost:5173/audit` (and `/clients`, `/users`). | "🔒 Access blocked". The API would also answer 403 (`curl` in `docs/api_demo.md` §2). |
| 2.2c | As the client, open case M.C. 995/2023. | No **Notes** tab; the Billing tab shows invoices only (clients have no privilege on `case_note` / `time_entry`). |
| 2.2d | Terminal: `make demo-security` | Connected as `app_api` (superuser f, bypass_rls f, inherits f). A counts table with admin 100 / lawyer 19 / client 1 cases. S2: lawyer sees 0 rows of case 1 and updates 0. S3: client `SELECT case_note` → `permission denied`, `INSERT INTO payment` → denied. S4: one audit row with the lawyer's id, `High → Urgent`. Ends `SECURITY DEMO PASSED`. |
| 2.2e | As **admin**, open **Audit log**. | Empty on a fresh seed (seeding is not audited). Change a case's priority on its Overview tab (*Change*) → *Refresh* → an `UPDATE legal_case` row by `admin.office`; click it: the side panel shows the old → new value. |

### 2.3 One bad input, three layers (the **Validation demo** toggle)

As **admin**: Cases → search `995` → **M.C. 995/2023** → **Billing** → invoice **#5** (Overdue) → *Open* → the side panel's *Record payment* form.

| # | amount | toggle | result shown under the field / in the red banner |
|---|---|---|---|
| a | `0` | off | "Amount must be greater than 0" · **caught by: browser (Zod)** |
| b | `0` | **on** | "Input should be greater than 0" · **caught by: API (Pydantic)** |
| c | `20000` | off | "Amount exceeds the outstanding balance (16520.00)" · **browser** |
| d | `20000` | **on** | "Overpayment rejected: Rs 20000 exceeds the outstanding balance of Rs 16520.00 on invoice 5" + hint · **caught by: database (PostgreSQL)** |

Message: (b) Pydantic knows the *shape* of the input; (d) only the database knows the *data*: the balance,
read under `SELECT … FOR UPDATE` inside `record_payment()`. Optional second example as the **lawyer**: case
**S.C. 168/2026** (case 4) → Hearings → schedule on `2026-02-01` → browser "must be after the filing date";
toggle on → database "Hearing date 2026-02-01 must be after the filing date 2026-02-20". Switch the toggle **off** afterwards.

---

## 3. Partial output — Person C (3½ min)

Keep `docs/demo_files/legal_notice_sunrise.txt` and `docs/demo_files/payment_demand_sunrise.txt` ready in Explorer for drag-and-drop. Use a private window for
the new client.

| step | who / where | do | expected |
|---|---|---|---|
| 3.1 | signed out · `/signup` (*Create an account* on the sign-in page) | Individual, Asha / Deshpande, `asha.deshpande@example.com`, `+919845011122`, "No. 12, 4th Cross, Malleshwaram", Bengaluru, `560003`, username `asha.deshpande`, password `Malleshwaram@2026` (twice) | Signed straight in as a **client**: dashboard with no cases; nav shows Dashboard, Cases, Search, Help. (Optional: first type pincode `56003`: browser error; a weak password turns the strength meter red.) |
| 3.2 | admin · Users | Filter role *client*, search `deshpande` | `asha.deshpande` · client · Asha Deshpande · **Active**, linked to a client number. Lawyers are never self-registered: they come from *New lawyer* on this page. |
| 3.3 | admin · Cases | *New case*: client **Asha Deshpande** (pick her by name; the number in brackets is her id), court *City Civil and Sessions Court, Bengaluru*, `O.S. 5555/2026`, title `Asha Deshpande vs Sunrise Builders Pvt. Ltd.`, Property, High | Toast "Case opened", and the case page opens: Open · High · Property · filed 30 Nov 2026 · 0 days. The address bar shows the new case id. |
| 3.4 | admin · Overview → Assign lawyer | Chakradhar Rai, **Lead** | The window shows the case priority (High) and lists only lawyers with the *Property* specialization, each with experience, active cases and win rate, fewest active cases first. After *Assign*, he appears as Lead. |
| 3.5 | lawyer (other window) | Cases | Total is now **20**, and O.S. 5555/2026 is listed: the assignment changed what RLS shows him. In Asha's window, Cases now lists it too. |
| 3.6 | lawyer · O.S. 5555/2026 · Hearings | *Schedule hearing*: `2026-12-03`, First Hearing, Sowmya Kattimani | Toast "Hearing #1 scheduled · 03 Dec 2026". The timeline shows it as *Scheduled*. |
| 3.7 | lawyer · Documents | Drag `legal_notice_sunrise.txt` onto the upload panel, type **Legal Notice**, *Upload* | Toast "Uploaded "legal notice sunrise"" with the number of characters extracted. Listed with a TXT icon; the analysis badge goes *Pending* → *Processing* → **Done** within about a second (the tab polls). Click the row's chevron: the insights panel shows the parties with their roles, dates, provisions, the case type with its confidence bar ("Why" lists the keyword evidence), and deadline chips. *View text* opens the text in a side panel. |
| 3.7a | lawyer · Documents | Drag `payment_demand_sunrise.txt` onto the upload panel, type **Legal Notice**, *Upload*; expand its row | Badge reaches **Done**, and the row shows "deadline in 3 days" in red. The panel's deadline chip is red: **03 Dec 2026 · urgent · in 3 d** (the notice says "on or before 03.12.2026"; today is pinned to 30 Nov 2026, and urgent = within 7 days). Parties: *Sunrise Builders Private Limited* (Addressee) and *Asha Deshpande* (Notice sender). |
| 3.7b | lawyer · Dashboard | — | The **Urgent deadlines** card lists 03 Dec 2026 for O.S. 5555/2026 with the document and the client. The card is RLS-scoped: Asha (client) sees the same row on her dashboard; a lawyer not on the case and other clients do not. Back in Documents, *Re-analyse* moves the badge back through Processing to Done and the panel shows *Analysis #2* (the earlier result is kept). |
| 3.8 | lawyer · Search | `encroachment compound wall` | One result card "legal notice sunrise" (title defaults to the file name) for O.S. 5555/2026 with **encroachment**, **compound**, **wall** highlighted. Clicking the card opens the case's Documents tab. |
| 3.9 | lawyer · O.S. 5555/2026 · Billing | *Log billable hours*: `3.5`, "Drafting legal notice and plaint" | Toast "Logged 3.5 h on 30 Nov 2026 · ₹5,250.00 at ₹1,500.00/h"; the time-entry table shows the row. |
| 3.10 | admin · O.S. 5555/2026 · Billing | *Generate invoice* (the period defaults to 01 Nov 2026 – 30 Nov 2026) | Toast "Invoice #… raised", and the invoice side panel opens: subtotal ₹5,250.00 · GST 18% ₹945.00 · total **₹6,195.00** · Unpaid · due 30 Dec 2026. Read the invoice number from the panel title. |
| 3.11 | admin · same invoice panel | Record payment `5000`, UPI | Toast "Payment #1 recorded · Invoice is now Partially Paid, outstanding ₹1,195.00." |
| 3.12 | Asha's window · Cases → her case → Billing | Refresh | She sees her one case and the invoice (Partially Paid), but no Notes tab and no time entries. |
| 3.13 | admin · Dashboard | — | **71** open cases · **8** hearings in 7 days (new 03 Dec row in the table) · **Urgent deadlines** card: one row, 03 Dec 2026 for O.S. 5555/2026 (Lead: Chakradhar Rai) · billed ₹1,12,50,120 · collected ₹76,56,675. |
| 3.14 | admin · Audit log | Refresh; filter table `legal_case`, then clear | New rows: `client INSERT` and `app_user INSERT` (changed by `self-signup`), `legal_case INSERT`, `case_assignment INSERT`, `hearing INSERT`, `document INSERT` and `document UPDATE` (analysis status Pending → Processing → Done, changed by the uploading lawyer), `invoice INSERT/UPDATE`, `payment INSERT`, each by the user who made the change. Click a row for the before → after diff in a side panel. |

Alternative to 3.1 (walk-in client without a login): admin · **Clients → New client** with the same details;
the toast shows "Client #… Asha Deshpande registered." Do not do both with the same email: the second one
fails with "caught by: database" on the email field (`uq_client_email`), which is a good extra validation example.

---

## 4. Document insights and semantic search — Person C (2 min)

1. Open the case used for the upload in Part 3. On **Documents**, open the
   uploaded legal notice and show its analysis status and the extracted parties,
   dates or provisions. When it reaches **Done**, choose **Re-analyse** and show
   the new run. Use seeded case 90 and its supply agreement if the upload is
   still processing.
2. Open the admin Dashboard and show **Urgent deadlines**. Explain that the
   seeded data uses 30 Nov 2026 as the reference date. If the list is empty,
   use the deadline report from the API demo to show the current results.
3. Open **Search** and enter `contract for renting commercial premises`.
   Run it in **Keyword** and switch to **Semantic** with the same query.
   Open a lease agreement result. Explain that semantic ranking uses the
   embedding of the document text and that keyword mode can match exact phrases.
4. Repeat the semantic search as the client. Explain that PostgreSQL filters
   documents to the signed-in client's cases before returning results. The
   insights view observes the same access rules.

Use [the API walkthrough](api_demo.md#6-document-insights-deadlines-and-semantic-search)
if the browser is unavailable.

## If something breaks

| symptom | fix (fast) |
|---|---|
| Red banner "Cannot reach the API. Is `make api` running?" | Start `make api` (or `make dev`); check `curl http://localhost:8000/health`. |
| `/health` says database unavailable / "connection refused" | `make up` (starts the local cluster on :5433). |
| Login says "Too many failed login attempts" | The lockout is in memory: restart `make api`, or use another demo user. |
| A new API route returns 404 right after editing code | uvicorn missed a reload: stop and restart `make api`. |
| Data looks wrong, or the demo was already run once (Asha already exists) | `make seed-full` (about 60 s; resets data **and** sequences, then analyses every document). Then log in again. |
| "Port 5173 / 8000 is already in use" | `netstat -ano \| grep :8000` → `taskkill //F //PID <pid>`, then restart. |
| Logged out unexpectedly | The JWT expired (60 min) or the API restarted with another secret; log in again. |
| The UI itself fails | Show the same steps with the curl commands in `docs/api_demo.md` or in Swagger (`/docs` → *Authorize*). |
| `make demo-validation` / `demo-security` fails | `make reset && make seed-full`, then rerun; `make test` runs both and prints PASS/FAIL. |

---

## Manual UI checklist (run once before the demo)

Automated checks: `make test`, `make api-test` (then `make seed-full`), `make web-build`. The UI itself is checked by hand:

- [ ] Login page shows the three quick-fill buttons (dev server only); a wrong password shows "Invalid credentials · caught by: API".
- [ ] Sidebar card shows name, username and role badge; *Sign out* returns to the login page.
- [ ] Sign-up (`/signup`): weak password → strength meter + browser error; a taken username or email → "caught by: database"; success signs you in as a client.
- [ ] Help: `/help` opens signed out (link on the login page) and signed in (sidebar); the "On this page" links jump to sections.
- [ ] Nav: admin sees Dashboard, Cases, Clients, Search, Users, Audit log, Help; lawyer has no Users or Audit log; client sees Dashboard, Cases, Search, Help only.
- [ ] Dashboard numbers match table 2.1 for all three users; the bar chart and revenue chart render (admin and lawyer).
- [ ] Cases: search box (debounced), the three filters and Next/Previous paging work; rows link to the detail page.
- [ ] Case detail: all five tabs load for admin; clients have no Notes tab.
- [ ] Overview: status form rejects "Closed" without a closing date (browser), and a closing date before filing (database `chk_case_closing_after_filing` with the toggle on).
- [ ] Hearings: the schedule form only lists judges of the case's court; the timeline shows scheduled vs recorded hearings.
- [ ] Documents: file-type icons; clicking a row opens the side-panel viewer; drag-and-drop and click-to-browse both work; a `.exe` is rejected by the browser, and with the toggle on by the API ("Only .pdf, .docx and .txt"); the viewer shows the text.
- [ ] Billing: amounts as ₹1,23,456.00 and dates as 30 Nov 2026; hours `0.3` → browser, then API with the toggle on; invoice and payment flows as in part 3.
- [ ] Clients: create, edit, duplicate email → "uq_client_email · caught by: database" on the email field.
- [ ] Search: snippets highlighted, links open the right case, a client only finds their own documents.
- [ ] Semantic search: the opening excerpt renders, changing modes keeps the query, and client results respect case access.
- [ ] Insights: the uploaded notice reaches Done, re-analysis queues a new run, and the deadline card respects case access.
- [ ] Audit log: table and operation filters work; rows appear after a change; clicking a row opens the diff side panel (and raw JSON).
- [ ] Users (admin): create a lawyer with two specializations and sign in as them; reset a password; disable a user (they can no longer sign in), then enable again. Disabling yourself shows "You cannot disable your own account · caught by: database".
- [ ] Reloading the browser on a deep link (e.g. `/cases/4?tab=billing`) keeps you signed in and on that tab.
- [ ] Validation demo toggle is **off** at the end.
