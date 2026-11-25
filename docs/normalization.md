# Normalization — Legal Case Management & Document Analysis System

This document derives the relational schema in `db/01_schema.sql` from a single unnormalized
"CaseSheet", step by step through 1NF, 2NF, 3NF and BCNF. All sample values are real rows from the
seeded database (`make seed`); names are fictional.

Notation: `X → Y` is a functional dependency (FD); keys are **bold**; `{…}` is a repeating group;
a *prime* attribute belongs to some candidate key.

---

## 1. The unnormalized relation: CaseSheet

A paper case file at the firm holds everything about one case on one sheet:

```
CaseSheet( case_id, court_case_no, title, case_type, status, priority, filing_date, closing_date,
           client_id, client_name(fname, lname), client_type, client_email,
           client_address(street, city, pincode), {client_phone},
           court_id, court_name, court_type, court_city, court_state,
           {lawyer_id, lawyer_name, bar_id, lawyer_email, enrollment_date, hourly_rate, supervisor_id,
            {specialization}, role, assigned_date},
           {hearing_no, hearing_date, purpose, outcome, next_date, judge_id, judge_name, designation, judge_appointed_on},
           {invoice_id, period_start, period_end, issue_date, due_date, subtotal, gst_amount, total_amount, invoice_status,
            {payment_no, amount, pay_date, mode}} )
```

It contains **composite** attributes (client name, address), **multivalued** attributes (phones,
specializations) and **repeating groups** (lawyers, hearings, invoices, and payments nested inside
invoices). Documents, notes, parties and time entries would add further groups; they are left out of
the walk-through because they decompose in exactly the same way as hearings and lawyers.

### 1.1 Sample rows (from the seeded data)

Client 32, *Mohini Buch*, has two criminal cases. The sheet for each case repeats her details:

| case_id | court_case_no | title | client | client_phone {…} | court | lawyers {…} | hearings {…} | invoices {payments} |
|---|---|---|---|---|---|---|---|---|
| 1 | S.C. 1222/2025 | State of Karnataka vs Mohini Buch | 32, Mohini Buch, 560098 Bengaluru | +918194872482, +919681594897, +919097970787 | 4, Principal District and Sessions Court, Mysuru (District Court) | {11 Faras Shetty, KAR/614/2018, ₹3,000/h, specs {Civil, Criminal}, Lead}, {1 Amara Issac, ₹12,000/h, Associate} | {1, 2025-11-12, First Hearing, Adjourned, judge 7 Amaira Maharaj}, {2, 2026-01-19, Interim Order, Interim Relief Granted, judge 7}, {3, 2026-05-25, …}, {4, 2026-11-05, Arguments, Adjourned, judge 8 Jason Swamy}, {5, 2026-12-12, Final Arguments, —} | {44, Jan 2026, ₹27,000 + ₹4,860 GST = ₹31,860, Paid, {1: ₹10,000 NEFT 2026-03-13}, {2: ₹21,860 NEFT 2026-03-18}} |
| 6 | S.C. 1288/2026 | … | 32, Mohini Buch, 560098 Bengaluru | (same three phones again) | … | … | … | … |

Lawyer 11 (Faras Shetty) appears on 12 case sheets and lawyer 1 (Amara Issac) on 8, each time with their full details. Judge 7
appears on every hearing of every case listed in court 4 (19 cases).

### 1.2 Anomalies

**Insertion anomalies**
* A client who has just registered (DFD process 1.0) but whose case is not yet filed cannot be stored:
  `case_id` is the key of the sheet and would be NULL.
* A newly enrolled lawyer with no cases, a new judge appointed to court 4, or a newly opened court
  cannot be recorded at all.
* A second specialization for Faras Shetty can only be recorded by editing every sheet he appears on.

**Update anomalies**
* Mohini Buch changes her mobile number: it must be changed in the sheets of case 1 *and* case 6.
  Missing one leaves two "current" phone lists.
* The firm raises Faras Shetty's hourly rate from ₹3,000 to ₹3,500: every sheet on which he appears
  must be edited, and an invoice computed from an un-updated sheet uses the old rate.
* Court 4 is renamed: 19 case sheets (and the judge data on every hearing in them) must change.

**Deletion anomalies**
* Case 6 is withdrawn and its sheet is deleted. If it had been Mohini Buch's only case, the firm would
  also lose her address and phone numbers.
* Deleting the last case heard by judge 8 deletes the only record that judge 8 sits at court 4.
* Deleting a case sheet deletes its invoices and payments, i.e. financial records the firm is legally
  required to keep. (In the final schema this is blocked twice: `ON DELETE RESTRICT` on `invoice.case_id`
  and trigger `trg_legal_case_block_delete`.)

---

## 2. First Normal Form (1NF)

1NF requires atomic attribute values and no repeating groups.

### 2.1 Atomic attributes (composite attributes)

| composite attribute | atomic columns |
|---|---|
| client name | `fname`, `lname` (Corporate clients: company name in `fname`, `lname` NULL) |
| client address | `street`, `city`, `pincode` |
| lawyer name | `fname`, `lname` |

### 2.2 Removing repeating groups

*Option A — flatten.* Putting one value of every group on each row gives
`CaseSheet1NF` with key **(case_id, phone, lawyer_id, specialization, hearing_no, invoice_id, payment_no)**.
For case 1 alone that is 3 phones × 4 lawyer-specialization combinations (2 lawyers × 2 specializations each) ×
5 hearings × 2 payments = 120 rows to express what the sheet says once. The relation is in 1NF but is the worst possible
design: independent multi-valued facts are multiplied together (a 4NF violation), and every anomaly above
gets worse.

*Option B — one relation per repeating group* (the standard approach, used from here on). Each group moves
to its own relation together with the key of the relation that owned it:

```
R_Case        ( **case_id**, court_case_no, title, case_type, status, priority, filing_date, closing_date,
                client_id, fname, lname, client_type, email, street, city, pincode,
                court_id, court_name, court_type, court_city, court_state )
R_Phone       ( **case_id, phone** )                         -- phone of the case's client
R_CaseLawyer  ( **case_id, lawyer_id**, lawyer_fname, lawyer_lname, bar_id, lawyer_email, lawyer_phone,
                enrollment_date, hourly_rate, supervisor_id, role, assigned_date )
R_Spec        ( **case_id, lawyer_id, specialization** )
R_Hearing     ( **case_id, hearing_no**, hearing_date, purpose, outcome, next_date,
                judge_id, judge_name, designation, judge_court_id, appointed_on )
R_InvPay      ( **case_id, invoice_id, payment_no**, client_id, period_start, period_end, issue_date, due_date,
                subtotal, gst_amount, total_amount, invoice_status, amount, pay_date, mode )
```

Every attribute is now atomic and single-valued: all six relations are in **1NF**.

### 2.3 Functional dependencies of the 1NF relations

From the business rules in `docs/data_spec.md`:

```
FD1  case_id        → court_case_no, title, case_type, status, priority, filing_date, closing_date, client_id, court_id
FD2  court_case_no  → case_id                                    (unique registry number)
FD3  client_id      → fname, lname, client_type, email, street, city, pincode
FD4  email          → client_id                                  (unique)
FD5  court_id       → court_name, court_type, court_city, court_state
FD6  lawyer_id      → lawyer_fname, lawyer_lname, bar_id, lawyer_email, lawyer_phone, enrollment_date, hourly_rate, supervisor_id
FD7  bar_id         → lawyer_id ;  lawyer_email → lawyer_id      (unique)
FD8  case_id, lawyer_id → role, assigned_date
FD9  case_id, hearing_no → hearing_date, purpose, outcome, next_date, judge_id
FD10 case_id, hearing_date → hearing_no                          (hearing dates strictly increase per case)
FD11 judge_id       → judge_name, designation, judge_court_id, appointed_on
FD12 invoice_id     → case_id, client_id, period_start, period_end, issue_date, due_date, subtotal, gst_amount, total_amount, invoice_status
FD13 case_id, period_start → invoice_id                          (one invoice per case per billing period)
FD14 invoice_id, payment_no → amount, pay_date, mode
FD15 subtotal       → gst_amount                                 (gst = round(subtotal × 0.18, 2))
FD16 subtotal, gst_amount → total_amount
```

Note that phones and specializations are **not** functionally determined by anything except the whole
row: a client has many phones, a lawyer many specializations (multi-valued dependencies
`client_id →→ phone`, `lawyer_id →→ specialization`).

---

## 3. Second Normal Form (2NF)

2NF: 1NF and no non-prime attribute depends on a *proper subset* of a candidate key (no partial
dependency). Relations with a single-attribute key (`R_Case`) are automatically in 2NF.

| relation | key | partial dependency found | decomposition |
|---|---|---|---|
| R_Phone | (case_id, phone) | the phone belongs to the **client**, not to the case: `case_id → client_id` and the fact is `client_id →→ phone` | `ClientPhone(**client_id, phone**)` (no case_id) |
| R_CaseLawyer | (case_id, lawyer_id) | FD6: `lawyer_id → fname, bar_id, hourly_rate, …` (part of the key) | `Lawyer(**lawyer_id**, …FD6…)` + `CaseAssignment(**case_id, lawyer_id**, role, assigned_date)` |
| R_Spec | (case_id, lawyer_id, specialization) | specialization depends on `lawyer_id` only (`lawyer_id →→ specialization`) | `LawyerSpecialization(**lawyer_id, specialization**)` |
| R_Hearing | (case_id, hearing_no) | none (judge data depends on `judge_id`, a non-key attribute — that is a 3NF issue) | — |
| R_InvPay | (case_id, invoice_id, payment_no) | FD12: `invoice_id → issue_date, total_amount, …` (part of the key); also `case_id` is itself determined by `invoice_id`, so the real key is (invoice_id, payment_no) | `Invoice(**invoice_id**, …FD12…)` + `Payment(**invoice_id, payment_no**, amount, pay_date, mode)` |

Removed FDs: FD6 out of `R_CaseLawyer`, FD12 out of `R_InvPay`; the MVDs for phones and specializations
now live in their own all-key relations.

Relations after 2NF:

```
R_Case(**case_id**, court_case_no, title, case_type, status, priority, filing_date, closing_date,
       client_id, fname, lname, client_type, email, street, city, pincode,
       court_id, court_name, court_type, court_city, court_state)
ClientPhone(**client_id, phone**)
Lawyer(**lawyer_id**, bar_id, fname, lname, email, phone, enrollment_date, hourly_rate, supervisor_id)
LawyerSpecialization(**lawyer_id, specialization**)
CaseAssignment(**case_id, lawyer_id**, role, assigned_date)
R_Hearing(**case_id, hearing_no**, hearing_date, purpose, outcome, next_date, judge_id, judge_name, designation, judge_court_id, appointed_on)
Invoice(**invoice_id**, case_id, client_id, period_start, period_end, issue_date, due_date, subtotal, gst_amount, total_amount, status)
Payment(**invoice_id, payment_no**, amount, pay_date, mode)
```

The update anomaly "raise Faras Shetty's rate" is gone: the rate is stored once in `Lawyer`.
The insertion anomaly "a lawyer with no cases" is gone too.

---

## 4. Third Normal Form (3NF)

3NF: 2NF and no non-prime attribute is *transitively* dependent on a key (for every non-trivial
`X → A`, X is a superkey or A is prime).

| relation | transitive dependency | decomposition |
|---|---|---|
| R_Case | `case_id → client_id → fname, lname, email, street, city, pincode` (FD1 + FD3) | `Client(**client_id**, fname, lname, email, client_type, street, city, pincode, reg_date)`; `LegalCase` keeps `client_id` as FK |
| R_Case | `case_id → court_id → court_name, court_type, city, state` (FD1 + FD5) | `Court(**court_id**, court_name, court_type, city, state)`; `LegalCase` keeps `court_id` |
| R_Hearing | `(case_id, hearing_no) → judge_id → judge_name, designation, court_id, appointed_on` (FD9 + FD11) | `Judge(**judge_id**, name, designation, court_id, appointed_on)`; `Hearing` keeps `judge_id` |
| Invoice | `invoice_id → subtotal → gst_amount` and `→ total_amount` (FD15, FD16) | kept on purpose — see §8 |
| Invoice | `invoice_id → case_id → client_id` | kept on purpose (billing snapshot) and enforced by trigger — see §8 |

The update anomaly "court 4 is renamed" is gone (one row in `court`), and so is the deletion anomaly
"deleting judge 8's last case forgets judge 8" (`judge` is independent of hearings).

### A dependency we deliberately did not decompose: `pincode → city`

In practice an Indian PIN code usually identifies a post-office area within one city, so `pincode → city`
looks like a transitive dependency inside `client`. We keep `city` in `client` because (1) the FD is
not reliable — several PIN codes cover areas whose postal "city" differs from the locality people write;
(2) we maintain no authoritative PIN-code master table, so a `Pincode(pincode, city)` relation would itself be
user-entered data with the same error rate; (3) the address is a composite attribute captured as typed on
the client's KYC form. This is a conscious 3NF relaxation of an *approximate* FD, not an oversight.

---

## 5. Boyce–Codd Normal Form (BCNF)

BCNF: for every non-trivial FD `X → Y`, X is a superkey. Every relation of the final schema satisfies this
(table in §6). The interesting cases are relations with **more than one candidate key** and relations
where a 3NF design would have been tempting.

### 5.1 Relations with several candidate keys — still BCNF

* `legal_case`: keys `{case_id}` and `{court_case_no}`. Every determinant (FD1, FD2) is one of them.
* `lawyer`: keys `{lawyer_id}`, `{bar_id}`, `{email}`.
* `hearing`: keys `{case_id, hearing_no}` and `{case_id, hearing_date}` (FD9, FD10).
* `invoice`: keys `{invoice_id}` and `{case_id, period_start}` (FD12, FD13).
* `app_user`: keys `{user_id}`, `{username}`; `lawyer_id` and `client_id` are unique where not NULL.

### 5.2 The 3NF-but-not-BCNF trap: who presides over a case

Suppose we had modelled "case is heard at a court by a judge" as one relation

```
Bench(case_id, court_id, judge_id)
FDs:  case_id, court_id → judge_id        (a case in a given court has one presiding judge)
      judge_id → court_id                 (a judge sits at exactly one court — FD11)
Candidate keys: {case_id, court_id}, {case_id, judge_id}
```

`Bench` is in **3NF**: in `judge_id → court_id` the right-hand side `court_id` is prime. It is **not
BCNF**: `judge_id` is not a superkey. Anomaly: judge 8 transfers to another court — every `Bench` row for
judge 8 must change, and until all of them do, judge 8 sits at two courts.

BCNF decomposition on the violating FD `judge_id → court_id`:

```
Judge(**judge_id**, court_id, …)          -- the FD lives here, judge_id is the key
CaseJudge(**case_id, judge_id**)          -- in our schema: hearing(case_id, hearing_no, judge_id)
```

This decomposition is lossless (§7.3) but **does not preserve** `case_id, court_id → judge_id`, nor the
rule "the judge must sit at the case's court". That is the classic BCNF trade-off, and it is exactly the
design we use: `legal_case.court_id`, `judge.court_id` and `hearing.judge_id` are stored separately, and the
lost cross-table rule is enforced by trigger `trg_hearing_validate` ("Judge … does not sit at court …") and
by `schedule_hearing()`. The validation demo shows it rejecting such rows (TEST 39 and TEST 73).

### 5.3 `case_assignment` and "exactly one Lead"

"Each case has exactly one Lead" is **not** an FD over `case_assignment(case_id, lawyer_id, role, …)` —
`(case_id, role) → lawyer_id` holds only for `role = 'Lead'`, not for Associates. It is a conditional
uniqueness rule, implemented with the partial unique index
`uq_one_lead_per_case ON case_assignment (case_id) WHERE role = 'Lead'`. The relation's only FD is
FD8 with determinant `(case_id, lawyer_id)`, its key, so it is in BCNF.

---

## 6. Final schema — every relation

PK = primary key, CK = other candidate keys, FK = foreign keys. Unless stated, the FD set is
"key → every other attribute" plus the CK FDs.

| relation | PK | candidate keys | FKs | full FD set | NF | justification |
|---|---|---|---|---|---|---|
| court | court_id | (court_name, city) | — | court_id → court_name, court_type, city, state; (court_name, city) → court_id | BCNF | both determinants are keys |
| judge | judge_id | — | court_id → court | judge_id → name, designation, court_id, appointed_on | BCNF | single key, only key determines |
| client | client_id | email | — | client_id → fname, lname, email, client_type, street, city, pincode, reg_date; email → client_id | BCNF* | *pincode → city deliberately not treated as an FD (§4) |
| client_phone | (client_id, phone) | — | client_id → client (CASCADE) | none non-trivial (all-key) | BCNF (4NF) | **multivalued attribute** `phone` of client |
| lawyer | lawyer_id | bar_id, email | supervisor_id → lawyer | lawyer_id → bar_id, fname, lname, email, phone, enrollment_date, hourly_rate, supervisor_id; bar_id → lawyer_id; email → lawyer_id | BCNF | all determinants are keys; **recursive** 1:N supervision |
| lawyer_specialization | (lawyer_id, specialization) | — | lawyer_id → lawyer (CASCADE) | none non-trivial (all-key) | BCNF (4NF) | **multivalued attribute** of lawyer |
| party | party_id | — | — | party_id → name, party_type, contact | BCNF | names are not unique (two "Ramesh Kumar"s) |
| legal_case | case_id | court_case_no | client_id → client, court_id → court | case_id → court_case_no, title, case_type, status, priority, filing_date, closing_date, client_id, court_id; court_case_no → case_id | BCNF | both determinants are keys |
| case_assignment | (case_id, lawyer_id) | — | case_id → legal_case, lawyer_id → lawyer (CASCADE) | (case_id, lawyer_id) → role, assigned_date | BCNF | **M:N junction** Lawyer–Case with relationship attributes |
| case_party | (case_id, party_id) | — | case_id, party_id (CASCADE) | (case_id, party_id) → party_role, engagement_date | BCNF | **M:N junction** Party–Case |
| case_note | note_id | — | case_id → legal_case, lawyer_id → lawyer | note_id → case_id, lawyer_id, note_type, content, created_on | BCNF | author ∈ case's lawyers enforced by trigger |
| hearing | (case_id, hearing_no) | (case_id, hearing_date) | case_id → legal_case (CASCADE), judge_id → judge | (case_id, hearing_no) → hearing_date, purpose, outcome, next_date, judge_id; (case_id, hearing_date) → hearing_no | BCNF | **weak entity** of legal_case, partial key hearing_no |
| document | doc_id | file_path | case_id → legal_case; (case_id, hearing_no) → hearing | doc_id → case_id, hearing_no, title, doc_type, file_format, upload_date, file_path, analysis_status, content_text, file_name, file_size_bytes; file_path → doc_id; (title, content_text) → search_vector | BCNF† | †search_vector is a generated column (§8) |
| nlp_analysis | (doc_id, analysis_no) | — | doc_id → document (CASCADE) | (doc_id, analysis_no) → model_version, analyzed_on, summary, predicted_type, urgency_flag, confidence, entities, key_clauses, citations | BCNF | **weak entity** of document (one row per model run) |
| time_entry | entry_id | — | case_id → legal_case, lawyer_id → lawyer | entry_id → case_id, lawyer_id, work_date, hours, description | BCNF | lawyer ∈ case's lawyers enforced by trigger |
| invoice | invoice_id | (case_id, period_start) | case_id → legal_case, client_id → client | invoice_id → all; (case_id, period_start) → invoice_id; subtotal → gst_amount; (subtotal, gst_amount) → total_amount; case_id → client_id | 2NF‡ | ‡ deliberate, CHECK/trigger-guarded denormalization (§8) |
| payment | (invoice_id, payment_no) | — | invoice_id → invoice (RESTRICT) | (invoice_id, payment_no) → amount, pay_date, mode | BCNF | **weak entity** of invoice, partial key payment_no |
| app_user | user_id | username; lawyer_id; client_id | lawyer_id → lawyer, client_id → client | user_id → username, password_hash, role, lawyer_id, client_id; username → user_id | BCNF | role ↔ FK consistency is a CHECK |
| audit_log | audit_id | — | — | audit_id → all | BCNF | append-only log; row_pk/old/new are JSONB snapshots by design |

Other ER features and where they went:

| ER feature | realisation |
|---|---|
| composite attribute *name* (client, lawyer) | `fname`, `lname` columns |
| composite attribute *address* (client) | `street`, `city`, `pincode` columns |
| multivalued *phone* (client) | `client_phone` |
| multivalued *specialization* (lawyer) | `lawyer_specialization` (ENUM) |
| derived *experience_yrs* (lawyer) | `v_lawyer.experience_yrs = age(app_today(), enrollment_date)` — not stored |
| derived *duration_days* (case) | `v_case.duration_days = coalesce(closing_date, app_today()) − filing_date` — not stored |
| derived *outstanding*, *days_overdue* (invoice) | `v_overdue_invoices`, `v_case_summary` — not stored |
| weak entities | `hearing` (of legal_case), `payment` (of invoice), `nlp_analysis` (of document) |
| M:N relationships | `case_assignment` (Lawyer–Case), `case_party` (Party–Case) |

---

## 7. Lossless join and dependency preservation

A binary decomposition of R into R1, R2 is **lossless** iff `R1 ∩ R2 → R1` or `R1 ∩ R2 → R2`
(the common attributes are a superkey of one side). It **preserves dependencies** iff
`(F1 ∪ F2)+ = F+`, where Fi are the FDs projected onto Ri.

### 7.1 R_CaseLawyer → Lawyer + CaseAssignment (2NF step)

* R = (case_id, lawyer_id, fname, lname, bar_id, email, phone, enrollment_date, hourly_rate, supervisor_id, role, assigned_date)
* R1 = Lawyer(lawyer_id, fname, …, supervisor_id), R2 = CaseAssignment(case_id, lawyer_id, role, assigned_date)
* R1 ∩ R2 = {lawyer_id}, and `lawyer_id → R1` (FD6). **Lossless.**

Check with the chase on a two-row instance: from R2 rows (1, 11, Lead, 2025-09-23) and (15, 11, Associate, 2026-08-06) and the
single R1 row for lawyer 11, the natural join produces exactly the two original R rows — no spurious tuple,
because each R2 row matches exactly one R1 row on the key lawyer_id.

* Dependencies: FD6 and FD7 lie entirely in R1; FD8 lies entirely in R2. F1 ∪ F2 = {FD6, FD7, FD8} = F.
  **Dependency preserving.**

### 7.2 R_InvPay → Invoice + Payment (2NF step)

* R1 = Invoice(invoice_id, case_id, client_id, period_start, …, status), R2 = Payment(invoice_id, payment_no, amount, pay_date, mode)
* R1 ∩ R2 = {invoice_id}, `invoice_id → R1` (FD12). **Lossless.**
* Tableau proof (rows = relations, columns = attributes; a = distinguished symbol):

  | | invoice_id | case_id … status | payment_no | amount, pay_date, mode |
  |---|---|---|---|---|
  | R1 | a1 | a2 … a11 | b13 | b14… |
  | R2 | a1 | b22 … b2,11 | a12 | a13… |

  Apply FD12 `invoice_id → case_id … status`: both rows agree on invoice_id (a1), so row R2's b-symbols in
  those columns become a2 … a11. Row R2 is now all-a → the decomposition is lossless.
* Dependencies: FD12, FD13, FD15, FD16 in R1; FD14 in R2. **Dependency preserving.**
  Invoice 44 of case 1 is reassembled from one invoice row and its payments 1 and 2 (₹10,000 + ₹21,860 = ₹31,860).

### 7.3 Bench → Judge + Hearing (BCNF step, §5.2)

* R1 = Judge(judge_id, court_id), R2 = Hearing-side (case_id, judge_id)
* R1 ∩ R2 = {judge_id}, `judge_id → court_id` (FD11), so judge_id is a key of R1. **Lossless.**
* Dependencies: F1 = {judge_id → court_id}, F2 = {} (no non-trivial FD among case_id, judge_id alone).
  `case_id, court_id → judge_id` is not implied by F1 ∪ F2. **Not dependency preserving** — the textbook
  price of BCNF. Recovered in the database by the trigger described in §5.2.

### 7.4 R_Case → LegalCase + Client + Court (3NF step)

* LegalCase ∩ Client = {client_id}, key of Client → lossless; (LegalCase ⋈ Client) ∩ Court = {court_id},
  key of Court → lossless. FD1 ⊆ LegalCase, FD3/FD4 ⊆ Client, FD5 ⊆ Court → **dependency preserving**.

---

## 8. Deliberate denormalization (and why it is safe)

| stored value | derivable from | why it is stored | what keeps it correct |
|---|---|---|---|
| `document.search_vector` | `title`, `content_text` | GIN full-text index for DFD 6.0 search; recomputing `to_tsvector` per query is too slow | `GENERATED ALWAYS AS (...) STORED`: the DB computes it on every insert/update; it cannot be written by anyone, so it cannot drift |
| `invoice.subtotal` | Σ hours × hourly_rate of the period's time entries | hourly rates change over time (FD6 is *current* rate); an invoice is a legal document frozen at issue time | computed once by `generate_invoice()`; time entries in a billed period could be edited later, but the invoice keeps what was billed |
| `invoice.gst_amount`, `total_amount` | `subtotal` (FD15, FD16) | printed on the tax invoice, needed for payment checks under row lock | `CHECK (gst_amount = round(subtotal × 0.18, 2))`, `CHECK (total_amount = subtotal + gst_amount)` — an inconsistent row cannot exist |
| `invoice.client_id` | `legal_case.client_id` | the invoice is addressed to the client at issue time; lets RLS/reports find a client's invoices without a join | trigger `trg_invoice_validate` rejects any mismatch |
| `invoice.status` | payments, `due_date`, today | indexed filter `(status, due_date)` for the overdue report | recomputed by trigger after every payment insert/update/delete; `refresh_all_invoice_statuses()` is the nightly job that flips Unpaid → Overdue |
| `hearing.next_date` | `hearing_date` of hearing n+1 | required by the data spec; the cause list printed for clients shows it | only `schedule_hearing()` creates hearings and it updates the previous row in the same transaction |
| `legal_case.status`, `closing_date` | last recorded hearing outcome | read on every screen; deriving it needs a "last hearing" subquery | `record_hearing_outcome()` updates both in the same transaction; `CHECK ((status = 'Closed') = (closing_date IS NOT NULL))` |
| `document.file_size_bytes` | the original upload (pdf/docx), not the extracted text | the original binary is not stored in the DB | metadata only; never used in computation |

Derived attributes that would be cheap to compute and have no history requirement — `experience_yrs`,
`duration_days`, outstanding balance, days overdue — are **not** stored; they exist only in views.
