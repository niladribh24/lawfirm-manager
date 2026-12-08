"""Malformed / edge-case payloads straight to the API.

Every request below must be REJECTED with a clean 4xx carrying {"error": {"message", "source", ...}}
(never a 5xx), and none of them may change a row: table counts are compared before and after.
Rows marked layer="database" are shapes the API accepts that only the DB can refuse.
"""
from __future__ import annotations

import sys

from common import Results, admin_username, client, hdr, q, username_for, wait_api

TABLES = ("client", "legal_case", "case_assignment", "hearing", "case_note", "time_entry", "invoice", "payment",
          "document", "app_user", "nlp_analysis")
HUGE = "A" * 100_000
SQLI = "'; DROP TABLE legal_case; --"
EMOJI = "Ünïcødé 😀🚀 \u202e reversed \u0000"


def counts() -> dict:
    return {t: q(f"SELECT count(*) AS n FROM {t}")[0]["n"] for t in TABLES}


def main() -> int:
    wait_api()
    r = Results("Input validation")
    http = client()
    A = hdr(admin_username())
    case = q("""SELECT c.case_id, c.filing_date, c.court_id, c.client_id, c.case_type FROM legal_case c
                WHERE c.status <> 'Closed' AND EXISTS (SELECT 1 FROM case_assignment a WHERE a.case_id = c.case_id AND a.role = 'Lead')
                ORDER BY c.case_id LIMIT 1""")[0]
    cid = case["case_id"]
    lead = username_for(lawyer_id=q("SELECT lawyer_id FROM case_assignment WHERE case_id = %s AND role = 'Lead'", (cid,))[0]["lawyer_id"])
    L = hdr(lead)
    judge = q("SELECT judge_id FROM judge WHERE court_id = %s LIMIT 1", (case["court_id"],))[0]["judge_id"]
    other_judge = q("SELECT judge_id FROM judge WHERE court_id <> %s LIMIT 1", (case["court_id"],))[0]["judge_id"]
    inv = q("SELECT invoice_id, total_amount FROM invoice WHERE status <> 'Paid' ORDER BY invoice_id LIMIT 1")[0]
    paid = q("SELECT invoice_id FROM invoice WHERE status = 'Paid' ORDER BY invoice_id LIMIT 1")[0]["invoice_id"]
    other_lawyer = q("""SELECT lawyer_id FROM lawyer WHERE lawyer_id NOT IN (SELECT lawyer_id FROM case_assignment WHERE case_id = %s)
                        ORDER BY lawyer_id LIMIT 1""", (cid,))[0]["lawyer_id"]
    good_client = {"client_type": "Individual", "fname": "Test", "lname": "Person", "email": "fuzz.person@example.com",
                   "street": "1 MG Road", "city": "Bengaluru", "pincode": "560001", "phones": ["+919876543210"]}

    cases = [
        # (name, method, path, headers, kwargs)
        ("client: empty body", "POST", "/clients", A, {"json": {}}),
        ("client: wrong types", "POST", "/clients", A, {"json": {**good_client, "fname": 123, "phones": "x"}}),
        ("client: huge name", "POST", "/clients", A, {"json": {**good_client, "fname": HUGE}}),
        ("client: NUL in city", "POST", "/clients", A, {"json": {**good_client, "city": "Benga\u0000luru", "email": "nul@example.com"}}),
        ("search keyword: NUL", "GET", "/search?q=lease%00agreement&mode=keyword", A, {}),
        ("search semantic: NUL", "GET", "/search?q=lease%00agreement&mode=semantic", A, {}),
        ("cases?q: NUL", "GET", "/cases?q=ab%00c", A, {}),
        ("client: invalid enum", "POST", "/clients", A, {"json": {**good_client, "client_type": "Alien"}}),
        ("client: bad email", "POST", "/clients", A, {"json": {**good_client, "email": "not-an-email"}}),
        ("client: 4 phones", "POST", "/clients", A, {"json": {**good_client, "phones": ["+919876543210"] * 4}}),
        ("client: extra field", "POST", "/clients", A, {"json": {**good_client, "is_admin": True}}),
        ("client: not JSON", "POST", "/clients", {**A, "Content-Type": "application/json"}, {"content": b"{not json"}),
        ("client: JSON array", "POST", "/clients", A, {"json": [good_client]}),
        ("case: bad case number", "POST", "/cases", A, {"json": {"client_id": case["client_id"], "court_id": case["court_id"],
                                                           "court_case_no": SQLI, "title": "x", "case_type": "Civil"}}),
        ("case: filing date year 9999", "POST", "/cases", A, {"json": {"client_id": case["client_id"], "court_id": case["court_id"],
                                                                  "court_case_no": "O.S. 9876/2026", "title": "Fuzz",
                                                                  "case_type": "Civil", "filing_date": "9999-12-31"}}),
        ("case: date not a date", "POST", "/cases", A, {"json": {"client_id": case["client_id"], "court_id": case["court_id"],
                                                            "court_case_no": "O.S. 9877/2026", "title": "Fuzz",
                                                            "case_type": "Civil", "filing_date": "2026-02-30"}}),
        ("case: negative ids", "POST", "/cases", A, {"json": {"client_id": -1, "court_id": -5, "court_case_no": "O.S. 9878/2026",
                                                         "title": "Fuzz", "case_type": "Civil"}}),
        ("case: id overflow", "GET", "/cases/99999999999999999999", A, {}),
        ("case: non-numeric id", "GET", "/cases/abc", A, {}),
        ("case: patch invalid status", "PATCH", f"/cases/{cid}", A, {"json": {"status": "Pending"}}),
        ("case: closing before filing (DB CHECK)", "PATCH", f"/cases/{cid}", A, {"json": {"status": "Closed", "closing_date": "1990-01-01"}}),
        ("hearing: before filing date (DB)", "POST", f"/cases/{cid}/hearings", L,
         {"json": {"hearing_date": "1990-01-01", "purpose": "First Hearing", "judge_id": judge}}),
        ("hearing: judge of another court (DB)", "POST", f"/cases/{cid}/hearings", L,
         {"json": {"hearing_date": "2026-12-20", "purpose": "First Hearing", "judge_id": other_judge}}),
        ("hearing: invalid purpose", "POST", f"/cases/{cid}/hearings", L,
         {"json": {"hearing_date": "2026-12-20", "purpose": "Party", "judge_id": judge}}),
        ("hearing: year 0001", "POST", f"/cases/{cid}/hearings", L,
         {"json": {"hearing_date": "0001-01-01", "purpose": "First Hearing", "judge_id": judge}}),
        ("time: 25 hours", "POST", f"/cases/{cid}/time-entries", L, {"json": {"hours": "25", "description": "x"}}),
        ("time: negative hours", "POST", f"/cases/{cid}/time-entries", L, {"json": {"hours": "-1", "description": "x"}}),
        ("time: NaN hours", "POST", f"/cases/{cid}/time-entries", L, {"json": {"hours": "NaN", "description": "x"}}),
        ("time: Infinity hours", "POST", f"/cases/{cid}/time-entries", L, {"json": {"hours": "Infinity", "description": "x"}}),
        ("time: huge description", "POST", f"/cases/{cid}/time-entries", L, {"json": {"hours": "1", "description": HUGE}}),
        ("time: future work date (DB?)", "POST", f"/cases/{cid}/time-entries", L, {"json": {"hours": "1", "description": "x", "work_date": "2099-01-01"}}),
        ("note: empty content", "POST", f"/cases/{cid}/notes", L, {"json": {"note_type": "General", "content": ""}}),
        ("note: huge content", "POST", f"/cases/{cid}/notes", L, {"json": {"note_type": "General", "content": HUGE * 3}}),
        ("note: invalid type", "POST", f"/cases/{cid}/notes", L, {"json": {"note_type": "Gossip", "content": "x"}}),
        ("assignment: second Lead (DB)", "POST", f"/cases/{cid}/assignments", A, {"json": {"lawyer_id": other_lawyer, "role": "Lead"}}),
        ("invoice: period reversed", "POST", f"/cases/{cid}/invoices", A, {"json": {"period_start": "2026-11-30", "period_end": "2026-11-01"}}),
        ("payment: negative", "POST", f"/invoices/{inv['invoice_id']}/payments", A, {"json": {"amount": "-100", "mode": "UPI"}}),
        ("payment: zero", "POST", f"/invoices/{inv['invoice_id']}/payments", A, {"json": {"amount": "0", "mode": "UPI"}}),
        ("payment: 1e308", "POST", f"/invoices/{inv['invoice_id']}/payments", A, {"json": {"amount": "1e308", "mode": "UPI"}}),
        ("payment: string amount", "POST", f"/invoices/{inv['invoice_id']}/payments", A, {"json": {"amount": "lots", "mode": "UPI"}}),
        ("payment: overpay (DB)", "POST", f"/invoices/{inv['invoice_id']}/payments", A,
         {"json": {"amount": str(inv["total_amount"] + 1), "mode": "NEFT"}}),
        ("payment: on Paid invoice (DB)", "POST", f"/invoices/{paid}/payments", A, {"json": {"amount": "1", "mode": "UPI"}}),
        ("payment: date before issue (DB)", "POST", f"/invoices/{inv['invoice_id']}/payments", A,
         {"json": {"amount": "1", "mode": "UPI", "pay_date": "1990-01-01"}}),
        ("payment: invalid mode", "POST", f"/invoices/{inv['invoice_id']}/payments", A, {"json": {"amount": "1", "mode": "Bitcoin"}}),
        ("list: page=-1", "GET", "/cases?page=-1", A, {}),
        ("list: size=100000", "GET", "/cases?size=100000", A, {}),
        ("deadlines: bad status", "GET", "/reports/deadlines?status=soon", A, {}),
        ("deadlines: case_id=0", "GET", "/reports/deadlines?case_id=0", A, {}),
        ("register: weak password", "POST", "/auth/register", {}, {"json": {**good_client, "username": "fuzz.user", "password": "x"}}),
    ]
    before = counts()
    for name, method, path, headers, kw in cases:
        resp = http.request(method, path, headers=headers, **kw)
        ok_status = 400 <= resp.status_code < 500
        try:
            err = resp.json().get("error") if isinstance(resp.json(), dict) else None
        except ValueError:
            err = None
        msg = (err or {}).get("message", "")
        r.check(f"{name}: {resp.status_code} {(err or {}).get('source', '?')}",
                ok_status and bool(msg), f"{resp.status_code} {resp.text[:200]}")
        if resp.status_code >= 500:
            print(f"    !! 5xx body: {resp.text[:300]}")
    after = counts()
    changed = {t: (before[t], after[t]) for t in TABLES if before[t] != after[t]}
    r.check("no table row counts changed", not changed, str(changed))
    junk = q("SELECT count(*) AS n FROM client WHERE email IN ('nul@example.com', 'emoji@example.com') "
             "OR email LIKE 'fuzz%%'")[0]["n"]
    r.check("no fuzz rows stored", junk == 0, str(junk))

    # accepted on purpose: SQL-looking text and emoji are ordinary data, stored literally via bound parameters
    resp = http.post("/clients", headers=A, json={**good_client, "fname": SQLI, "city": EMOJI.replace("\u0000", ""),
                                                  "email": "sqli.literal@example.com"})
    stored = q("SELECT fname, city FROM client WHERE email = 'sqli.literal@example.com'")
    r.check("SQL-ish name + emoji city accepted (201) and stored literally",
            resp.status_code == 201 and stored and stored[0]["fname"] == SQLI, f"{resp.status_code} {resp.text[:150]}")
    resp = http.get("/cases", params={"sort": "title;DROP TABLE legal_case", "q": "x' OR '1'='1"}, headers=A)
    r.check("unknown ?sort= is ignored or rejected, SQL-ish ?q= is a plain filter (no 5xx)",
            resp.status_code in (200, 422) and (resp.status_code == 422 or resp.json()["total"] == 0), resp.text[:150])
    r.check("legal_case still exists after the SQL-ish payload", q("SELECT to_regclass('legal_case') AS t")[0]["t"] is not None)
    return r.done()


if __name__ == "__main__":
    sys.exit(main())
