# Live API demo (copy-paste)

Prerequisites (Git Bash, from `legal-cms/`):

```bash
make up && make reset && make seed-full # database on localhost:5433, analysed and indexed
make api                                # in a second terminal: http://localhost:8000  (Swagger: /docs)
```

The demo writes to the database. Run `make seed-full` afterwards to restore the seeded state.
Demo logins (passwords are not repeated in the docs: run `make logins` and read `docs/LOGINS.md`;
the `pw` helper in step 0 reads them from `data/users_plaintext.csv`):

| role | username | notes |
|---|---|---|
| admin | `admin.office` | Firm Admin |
| lawyer | `adv.chakradhar.rai` | lawyer 17, Lead on case 4 (19 cases) |
| client | `sachin.angadi` | client 29, owns overdue invoice 5 |

## 0. Health and login

```bash
API=http://localhost:8000
curl -s $API/health; echo

pw() { awk -F, -v u="$1" '$1 == u {print $2}' data/users_plaintext.csv; }   # run from legal-cms/
login() { curl -s -X POST $API/auth/login --data-urlencode "username=$1" --data-urlencode "password=$2" \
          | sed -E 's/.*"access_token":"([^"]+)".*/\1/'; }
ADMIN=$(login admin.office "$(pw admin.office)")
LAWYER=$(login adv.chakradhar.rai "$(pw adv.chakradhar.rai)")
CLIENT=$(login sachin.angadi "$(pw sachin.angadi)")
A="Authorization: Bearer $ADMIN"; L="Authorization: Bearer $LAWYER"; C="Authorization: Bearer $CLIENT"
curl -s $API/auth/me -H "$L"; echo
```

## 1. Authentication & brute force

```bash
curl -s -X POST $API/auth/login -d 'username=admin.office&password=wrong'; echo       # 401 "Invalid credentials"
curl -s -X POST $API/auth/login -d 'username=no.such.user&password=x'; echo           # same message: no enumeration
for i in 1 2 3 4 5; do curl -s -o /dev/null -w '%{http_code} ' -X POST $API/auth/login -d 'username=victim&password=x'; done
curl -s -i -X POST $API/auth/login -d 'username=victim&password=x' | grep -E 'HTTP|Retry-After'   # 429, locked 15 min
curl -s $API/cases; echo                                                                # 401 Not authenticated
```

## 2. Same query, three roles (Row-Level Security)

```bash
for T in "$A" "$L" "$C"; do curl -s "$API/cases?size=1" -H "$T" | grep -o '"total":[0-9]*'; done   # 100 / 19 / 1
curl -s "$API/invoices?size=1" -H "$C" | grep -o '"total":[0-9]*'      # only the client's own invoices
curl -s $API/cases/1 -H "$L"; echo                                     # 404 - not assigned, hidden by RLS
curl -s $API/cases/1 -H "$C"; echo                                     # 404
curl -s $API/cases/12/notes -H "$C"; echo                              # 403 - clients never see internal notes
curl -s -X POST $API/clients -H "$C" -H 'Content-Type: application/json' -d '{}'; echo   # 403 - admin only
```

## 3. Validation: which layer caught it? (`"source"`)

```bash
J='Content-Type: application/json'
# Layer 2 - Pydantic (source=api)
curl -s -X POST $API/clients -H "$A" -H "$J" -d '{"client_type":"Individual","fname":"Ravi","lname":"Rao","email":"ravi@example.com",
  "street":"No. 1, 2nd Cross","city":"Mysuru","pincode":"57001","phones":["+919812345678"]}'; echo          # pincode
curl -s -X POST $API/cases/4/time-entries -H "$L" -H "$J" -d '{"hours":"0.3","description":"Call"}'; echo # 0.5 steps
curl -s -X POST $API/cases/4/time-entries -H "$L" -H "$J" -d '{"hours":"1","description":"x","lawyer_id":1}'; echo  # extra field

# Layer 3 - PostgreSQL (source=database): the request shape is valid, the data is not
curl -s -X POST $API/cases/4/hearings -H "$L" -H "$J" -d '{"hearing_date":"2026-02-01","purpose":"Evidence","judge_id":7}'; echo   # before filing
curl -s -X POST $API/invoices/5/payments -H "$A" -H "$J" -d '{"amount":"20000.00","mode":"NEFT"}'; echo                          # overpayment
curl -s -X POST $API/cases/4/assignments -H "$A" -H "$J" -d '{"lawyer_id":1,"role":"Lead"}'; echo                                # second Lead
curl -s -X PATCH $API/cases/7 -H "$A" -H "$J" -d '{"status":"Closed","closing_date":"2020-01-01"}'; echo                         # CHECK constraint
```

## 4. Happy paths

```bash
# open a case and staff it (admin)
id_of() { sed -E "s/^\{\"$1\":([0-9]+).*/\1/"; }       # first field of the JSON response
NEW=$(curl -s -X POST $API/cases -H "$A" -H "$J" -d '{"client_id":29,"court_id":4,"court_case_no":"O.S. 4321/2026",
  "title":"Sachin Angadi vs Demo Builders Pvt. Ltd.","case_type":"Civil","priority":"High"}' | id_of case_id); echo "case $NEW"
LID=$(curl -s "$API/lawyers?specialization=Civil&size=1" -H "$A" | sed -E 's/.*"lawyer_id":([0-9]+).*/\1/')
curl -s -X POST $API/cases/$NEW/assignments -H "$A" -H "$J" -d "{\"lawyer_id\":$LID,\"role\":\"Lead\"}"; echo

# schedule the next hearing on case 4 (lawyer 17 is the Lead; court 4, judge 7)
curl -s -X POST $API/cases/4/hearings -H "$L" -H "$J" -d '{"hearing_date":"2027-03-15","purpose":"Arguments","judge_id":7}'; echo

# upload a document (multipart) - text is extracted and full-text indexed
# (use a relative path: Git Bash rewrites '/tmp/...;filename=...' arguments)
printf 'LEGAL NOTICE. Pay Rs. 4,50,000 within 15 days or face arbitration proceedings.' > notice.txt
curl -s -X POST $API/cases/4/documents -H "$L" -F doc_type=Affidavit -F file=@notice.txt; echo
curl -s -X POST $API/cases/4/documents -H "$L" -F doc_type=Affidavit -F 'file=@notice.txt;filename=evil.exe'; echo   # 415

# note + billable hours (lawyer)
curl -s -X POST $API/cases/4/notes -H "$L" -H "$J" -d '{"note_type":"Strategy","content":"Press for early arguments."}'; echo
curl -s -X POST $API/cases/4/time-entries -H "$L" -H "$J" -d '{"hours":"2.5","description":"Drafting written arguments"}'; echo

# invoice November work for case 5 and collect it (admin)
INV=$(curl -s -X POST $API/cases/5/invoices -H "$A" -H "$J" -d '{"period_start":"2026-11-01","period_end":"2026-11-29"}' \
      | id_of invoice_id); echo "invoice $INV"
curl -s -X POST $API/invoices/$INV/payments -H "$A" -H "$J" -d '{"amount":"1000.00","mode":"UPI"}'; echo   # Partially Paid
curl -s $API/invoices/$INV -H "$A"; echo
```

## 5. Search, dashboard, reports

```bash
curl -s -G $API/search -H "$A" --data-urlencode 'q=arbitration' --data-urlencode 'limit=3'; echo        # <mark> snippets
curl -s -G $API/search -H "$A" --data-urlencode 'q="legal notice" -arbitration'; echo                  # websearch syntax
curl -s -G $API/search -H "$C" --data-urlencode 'q=section'; echo                                      # only the client's documents
curl -s -G $API/search -H "$A" --data-urlencode "q='; DROP TABLE legal_case; --"; echo                 # harmless (parameterised)
curl -s $API/hearings/upcoming -H "$L"; echo
curl -s $API/reports/dashboard -H "$C"; echo        # no caseload / revenue sections for clients
```

Swagger UI with an **Authorize** button (OAuth2 password flow): <http://localhost:8000/docs>.

## 6. Document insights, deadlines and semantic search

Use the admin token from step 0. The seeded document 1 belongs to case 90. Inspect
the latest analysis, then queue a fresh run and poll the analysis until the status
returns to Done and the analysis number increases.

```bash
curl -fsS "$API/cases/90/insights" -H "$A"; echo
curl -fsS "$API/documents/1/analysis" -H "$A"; echo
curl -fsS -X POST "$API/documents/1/reanalyze" -H "$A"; echo
curl -fsS "$API/documents/1/analysis" -H "$A"; echo
curl -fsS "$API/reports/deadlines?status=urgent" -H "$A"; echo
```

Compare both search modes using the same paraphrased query. Try the request with
the client token to see only hits from that client's cases.

```bash
curl -fsS -G "$API/search" -H "$A" --data-urlencode 'q=contract for renting commercial premises' --data 'mode=keyword&limit=5'; echo
curl -fsS -G "$API/search" -H "$A" --data-urlencode 'q=contract for renting commercial premises' --data 'mode=semantic&limit=5'; echo
curl -fsS -G "$API/search" -H "$C" --data-urlencode 'q=contract for renting commercial premises' --data 'mode=semantic&limit=5'; echo
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$API/documents/1/reanalyze" -H "$C"  # 403
```

Run `make search-eval` against the freshly seeded API to compare the modes across
eight queries.
