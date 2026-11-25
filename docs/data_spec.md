You are a senior data engineer. Write ONE self-contained Python 3.11 script, generate\_legal\_data.py,

that produces a realistic, internally consistent SYNTHETIC dataset for a DBMS project called

"Legal Case Management \& Document Analysis System" (an Indian law firm). Use only the standard

library plus Faker (locale en\_IN) and bcrypt. Use random.seed(42) and Faker.seed(42) so output is

reproducible. All people, firms, judges, case numbers and citations must be FICTIONAL.



=== CONTEXT: data stores from our DFD (Level 1) ===

D1 Clients, D2 Cases \& Notes, D3 Lawyers, D4 Hearings, D5 Courts \& Judges,

D6 Document Metadata, D7 Raw Documents, D8 NLP Insights, D9 Invoices \& Payments.

External actors: Client, Lawyer, Firm Admin, Court/Judiciary.

Processes the data must support: 1.0 Register client \& create case, 2.0 Assign lawyer,

3.0 Schedule \& record hearings, 4.0 Upload documents, 5.0 NLP document analysis,

6.0 Search \& case insights, 7.0 Billing \& payments (from billable hours), 8.0 Reports.



=== TABLES (write one CSV per table, header row, snake\_case, ISO dates YYYY-MM-DD) ===

D1

\- client(client\_id PK, fname, lname, email UNIQUE, client\_type {Individual, Corporate},

&#x20; street, city, pincode (6 digits), reg\_date)

&#x20; Corporate clients: fname = company name, lname empty.

\- client\_phone(client\_id FK, phone)  -- multivalued, 1-3 per client, +91 10-digit mobiles

D3

\- lawyer(lawyer\_id PK, bar\_id UNIQUE like 'KAR/1234/2015', fname, lname, email UNIQUE, phone,

&#x20; enrollment\_date, hourly\_rate INR {1500..12000}, supervisor\_id FK->lawyer NULL)

&#x20; Exactly 3 senior partners have supervisor\_id NULL; every other lawyer is supervised by someone

&#x20; with an earlier enrollment\_date. Hourly rate rises with seniority.

\- lawyer\_specialization(lawyer\_id FK, specialization {Civil, Criminal, Property, Family, Corporate})

&#x20; 1-3 per lawyer.

D5

\- court(court\_id PK, court\_name, court\_type {Supreme Court, High Court, District Court,

&#x20; Family Court, City Civil Court, Magistrate Court}, city, state)  -- 8 courts, mostly Karnataka

\- judge(judge\_id PK, name, designation, court\_id FK, appointed\_on)

D2

\- legal\_case(case\_id PK, court\_case\_no UNIQUE like 'O.S. 1452/2024' or 'Crl.P. 233/2025',

&#x20; title like 'Ramesh Kumar vs State of Karnataka', case\_type {Civil, Criminal, Property, Family},

&#x20; status {Open, In Progress, Adjourned, Closed}, priority {Low, Medium, High, Urgent},

&#x20; filing\_date, closing\_date NULL, client\_id FK, court\_id FK)

&#x20; Court must fit the case type (Family -> Family Court, Criminal -> Magistrate/Sessions/High Court).

\- case\_assignment(case\_id FK, lawyer\_id FK, role {Lead, Associate}, assigned\_date)

&#x20; Exactly ONE Lead per case; 0-2 Associates. Lead's specialization matches case\_type in >=85% of

&#x20; cases. assigned\_date >= filing\_date.

\- party(party\_id PK, name, party\_type {Individual, Organization, State}, contact)

\- case\_party(case\_id FK, party\_id FK, party\_role {Petitioner, Respondent, Accused, Complainant,

&#x20; Witness}, engagement\_date)

\- case\_note(note\_id PK, case\_id FK, lawyer\_id FK (must be assigned to that case),

&#x20; note\_type {Research, Client Meeting, Strategy, Court Update}, content (1-3 realistic sentences),

&#x20; created\_on >= assigned\_date)

D4

\- hearing(case\_id FK, hearing\_no (1..n per case, weak entity key = (case\_id, hearing\_no)),

&#x20; hearing\_date, purpose {First Hearing, Evidence, Arguments, Interim Order, Final Arguments,

&#x20; Judgment}, outcome {Adjourned, Order Reserved, Interim Relief Granted, Disposed, Dismissed,

&#x20; Decreed, Acquitted, Convicted, NULL if in the future}, next\_date NULL, judge\_id FK (judge of

&#x20; that case's court))

&#x20; Hearings are strictly increasing in date and > filing\_date; next\_date of hearing n = hearing\_date

&#x20; of hearing n+1. Closed cases end with a final outcome and closing\_date = last hearing\_date.

&#x20; About 10% of open cases have a hearing in the 7 days after 2026-11-30 (for urgency alerts).

D6 + D7

\- document(doc\_id PK, case\_id FK, hearing\_no NULL (set when the doc is an order/judgment produced

&#x20; at a hearing), title, doc\_type {FIR, Petition, Contract, Sale Deed, Lease Agreement, Legal Notice,

&#x20; Order, Judgment, Affidavit}, file\_format {pdf, docx, txt}, upload\_date >= filing\_date,

&#x20; file\_path 'documents/<doc\_id>.txt', analysis\_status {Pending, Done})

&#x20; FIRs only on Criminal cases; Sale Deed/Lease on Property; Petition for divorce/custody on Family.

\- For EVERY document row, write the full text to documents/<doc\_id>.txt, 300-900 words, in

&#x20; realistic Indian legal English and the correct structure for its type:

&#x20; \* FIR: police station, FIR no., date/time, complainant, accused, sections (mix IPC and BNS,

&#x20;   e.g. 'Section 318 BNS', 'Section 420 IPC'), facts of the incident.

&#x20; \* Judgment/Order: court, coram (judge), parties, counsel, facts, issues, cited precedents in

&#x20;   the form '(2019) 4 SCC 123' (fictional), held/ordered, compliance deadline.

&#x20; \* Contract/Sale Deed/Lease: parties, effective date, consideration in INR, clauses

&#x20;   (Termination, Indemnity, Arbitration, Governing Law, Confidentiality, Payment Terms),

&#x20;   notice period.

&#x20; \* Legal Notice: sender, recipient, demand, 'reply within 15 days' style deadline.

&#x20; Party names, dates and case numbers inside the text MUST match the SQL rows.

&#x20; About 20% of documents contain a deadline within 14 days of their upload\_date.

D8 (ground truth for testing our NLP; our NLP must NOT read this file)

\- nlp\_gold.jsonl: one JSON object per document:

&#x20; {doc\_id, case\_type, doc\_type, parties:\[...], dates:\[...], sections:\[...], citations:\[...],

&#x20;  clauses:\[...], deadline\_date or null, urgency\_flag (true if deadline <= 7 days from upload)}

D9

\- time\_entry(entry\_id PK, case\_id FK, lawyer\_id FK (assigned), work\_date, hours (0.5-8, step 0.5),

&#x20; description)  -- the "billable hours" flow in the DFD

\- invoice(invoice\_id PK, case\_id FK, client\_id FK (= case's client), issue\_date, due\_date

&#x20; (= issue\_date + 30), subtotal, gst\_amount (18%), total\_amount, status {Unpaid, Partially Paid,

&#x20; Paid, Overdue})

&#x20; subtotal = SUM(hours \* that lawyer's hourly\_rate) for the time entries in that billing month.

\- payment(invoice\_id FK, payment\_no (weak entity key), amount, pay\_date >= issue\_date,

&#x20; mode {UPI, NEFT, Cheque, Card, Cash})

&#x20; SUM(payments) <= total\_amount. Status: Paid if equal, Partially Paid if less, Overdue if

&#x20; unpaid past due\_date as of 2026-11-30, otherwise Unpaid.

Security / login

\- app\_user(user\_id PK, username UNIQUE, password\_hash (bcrypt), role {admin, lawyer, client},

&#x20; lawyer\_id FK NULL, client\_id FK NULL)  -- 2 admins (Firm Admin), one user per lawyer,

&#x20; one per client. Also write users\_plaintext.csv (username, password) for demo logins only.



=== VOLUMES ===

60 clients, 18 lawyers, 8 courts, 16 judges, 100 cases, 150 parties, \~350 hearings,

\~250 case notes, \~150 documents, \~600 time entries, \~120 invoices, \~150 payments.

Date range: 2023-01-01 to 2026-11-30. Case mix: 35% Civil, 30% Criminal, 20% Property, 15% Family.

Status mix: 30% Closed, rest open-type.



=== VALIDATION DEMO DATA ===

Write invalid\_rows/ with one small CSV per table containing 3-5 deliberately BAD rows, each with a

'violation' column explaining it (bad email, pincode with 5 digits, negative amount, hearing before

filing\_date, case with two Lead lawyers, payment exceeding invoice total, duplicate bar\_id,

FK to a non-existent client). These must NOT be in the main CSVs.



=== OUTPUT LAYOUT ===

data/csv/<table>.csv, data/documents/<doc\_id>.txt, data/nlp\_gold.jsonl,

data/invalid\_rows/\*.csv, data/load.sql (PostgreSQL \\copy commands in foreign-key order),

data/README.md (row counts per table, the rules above, how to load).



=== SELF-CHECK ===

At the end, the script must run assertions for every rule above (FK integrity, one Lead per

case, date ordering, invoice totals, payment sums, status logic, text-to-row consistency) and

print a summary table of row counts. It must fail loudly if any check fails.



Return only the complete script, then a 5-line note on how to run it.

