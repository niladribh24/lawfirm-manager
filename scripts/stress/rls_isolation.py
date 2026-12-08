"""RLS isolation through every read endpoint, per role, against a running API.

Picks (from the database, as owner):
  * client A and client B with different cases, each with documents and an invoice
  * lawyer L_in assigned to B's case, lawyer L_out with no assignment on it
Then checks that A and L_out get 404 (never 403, never data) for B's case and its children, that lists,
counts, deadline reports and every search mode leave B's rows out, and that error texts do not echo
B's titles. Re-analyse: only admin and the case's lawyers may queue it.

    .venv/Scripts/python.exe scripts/stress/rls_isolation.py
"""
from __future__ import annotations

import sys

from common import Results, admin_username, client, hdr, q, username_for, wait_api


def pick() -> dict:
    # B: a client whose case has documents with analysis + deadlines if possible, and an invoice
    b = q("""
        SELECT c.client_id, c.case_id, c.court_case_no, c.title,
               (SELECT min(doc_id) FROM document d WHERE d.case_id = c.case_id) AS doc_id,
               (SELECT min(invoice_id) FROM invoice i WHERE i.case_id = c.case_id) AS invoice_id
        FROM legal_case c
        WHERE EXISTS (SELECT 1 FROM document d WHERE d.case_id = c.case_id)
          AND EXISTS (SELECT 1 FROM invoice i WHERE i.case_id = c.case_id)
          AND EXISTS (SELECT 1 FROM app_user u WHERE u.client_id = c.client_id)
        ORDER BY (SELECT count(*) FROM nlp_analysis n JOIN document d USING (doc_id)
                  WHERE d.case_id = c.case_id AND jsonb_array_length(n.deadlines) > 0) DESC, c.case_id
        LIMIT 1""")[0]
    a = q("""
        SELECT c.client_id FROM legal_case c JOIN app_user u ON u.client_id = c.client_id
        WHERE c.client_id <> %s AND EXISTS (SELECT 1 FROM document d WHERE d.case_id = c.case_id)
        ORDER BY c.client_id LIMIT 1""", (b["client_id"],))[0]
    l_in = q("SELECT lawyer_id FROM case_assignment WHERE case_id = %s ORDER BY role, lawyer_id LIMIT 1",
             (b["case_id"],))[0]["lawyer_id"]
    l_out = q("""SELECT l.lawyer_id FROM lawyer l JOIN app_user u ON u.lawyer_id = l.lawyer_id
                 WHERE u.is_active AND NOT EXISTS (SELECT 1 FROM case_assignment ca
                                    WHERE ca.case_id = %s AND ca.lawyer_id = l.lawyer_id)
                 ORDER BY l.lawyer_id LIMIT 1""", (b["case_id"],))[0]["lawyer_id"]
    b_hearing = q("SELECT min(hearing_no) AS h FROM hearing WHERE case_id = %s", (b["case_id"],))[0]["h"]
    # a distinctive word sequence from B's first document, for keyword search
    text = q("SELECT title, content_text FROM document WHERE doc_id = %s", (b["doc_id"],))[0]
    return {
        "B": b, "doc_title": text["title"], "doc_text": text["content_text"], "hearing_no": b_hearing,
        "client_a": username_for(client_id=a["client_id"]), "client_a_id": a["client_id"],
        "client_b": username_for(client_id=b["client_id"]),
        "lawyer_in": username_for(lawyer_id=l_in), "lawyer_out": username_for(lawyer_id=l_out),
        "lawyer_out_id": l_out,
    }


def leaks(resp_text: str, secrets: list[str]) -> list[str]:
    low = resp_text.lower()
    return [s for s in secrets if s and s.lower() in low]


def main() -> int:
    wait_api()
    s = pick()
    B = s["B"]
    r = Results("RLS isolation")
    print(f"  subjects: B=case {B['case_id']} ({B['court_case_no']}), doc {B['doc_id']}, invoice {B['invoice_id']}; "
          f"client A={s['client_a']}, client B={s['client_b']}, lawyer in={s['lawyer_in']}, out={s['lawyer_out']}")
    secrets = [B["title"], B["court_case_no"], s["doc_title"]]
    http = client()

    hidden = [
        ("case detail", f"/cases/{B['case_id']}"),
        ("case documents", f"/cases/{B['case_id']}/documents"),
        ("case insights", f"/cases/{B['case_id']}/insights"),
        ("case hearings", f"/cases/{B['case_id']}/hearings"),
        ("document", f"/documents/{B['doc_id']}"),
        ("document download", f"/documents/{B['doc_id']}/download"),
        ("document analysis", f"/documents/{B['doc_id']}/analysis"),
        ("invoice", f"/invoices/{B['invoice_id']}"),
        ("case notes", f"/cases/{B['case_id']}/notes"),
        ("time entries", f"/cases/{B['case_id']}/time-entries"),
    ]
    # positive control: the owner (client B) and the case's lawyer can read them
    for who in ("client_b", "lawyer_in"):
        for name, path in hidden[:8]:
            resp = http.get(path, headers=hdr(s[who]))
            r.check(f"{who} can read {name}", resp.status_code == 200, f"{resp.status_code} {resp.text[:120]}")

    for who in ("client_a", "lawyer_out"):
        for name, path in hidden:
            resp = http.get(path, headers=hdr(s[who]))
            role_guarded = who == "client_a" and name in ("case notes", "time entries")
            expected = (403, 404) if role_guarded else (404,)    # clients may not read notes/time at all (role)
            r.check(f"{who} gets {'/'.join(map(str, expected))} on {name}", resp.status_code in expected,
                    f"{resp.status_code} {resp.text[:160]}")
            bad = leaks(resp.text, secrets)
            r.check(f"{who} {name}: error text leaks nothing", not bad, f"leaked {bad}")

        # lists and counts
        cases = http.get("/cases", params={"size": 100}, headers=hdr(s[who])).json()
        ids = {c["case_id"] for c in cases["items"]}
        r.check(f"{who} case list excludes case {B['case_id']}", B["case_id"] not in ids)
        if who == "client_a":
            truth = q("SELECT count(*) AS n FROM legal_case WHERE client_id = %s", (s["client_a_id"],))[0]["n"]
        else:
            truth = q("SELECT count(DISTINCT case_id) AS n FROM case_assignment WHERE lawyer_id = %s",
                      (s["lawyer_out_id"],))[0]["n"]
        r.check(f"{who} case total equals own count ({truth})", cases["total"] == truth, f"API total {cases['total']}")
        inv = http.get("/invoices", params={"size": 100}, headers=hdr(s[who])).json()
        r.check(f"{who} invoice list excludes invoice {B['invoice_id']}",
                B["invoice_id"] not in {i["invoice_id"] for i in inv["items"]})
        dl = http.get("/reports/deadlines", params={"case_id": B["case_id"]}, headers=hdr(s[who]))
        r.check(f"{who} /reports/deadlines?case_id=B is empty", dl.status_code == 200 and dl.json()["total"] == 0,
                f"{dl.status_code} {dl.text[:160]}")
        dl_all = http.get("/reports/deadlines", params={"size": 100}, headers=hdr(s[who])).json()
        r.check(f"{who} /reports/deadlines has no row of case B",
                all(x["case_id"] != B["case_id"] for x in dl_all["items"]))
        up = http.get("/hearings/upcoming", headers=hdr(s[who]))
        r.check(f"{who} /hearings/upcoming has no row of case B",
                up.status_code == 200 and all(x.get("case_id") != B["case_id"] for x in (up.json() if isinstance(up.json(), list) else up.json().get("items", []))),
                up.text[:160])
        dash = http.get("/reports/dashboard", headers=hdr(s[who]))
        r.check(f"{who} dashboard does not mention case B", dash.status_code == 200 and not leaks(dash.text, secrets[:2]))

        # every search mode: by case number, by document title, by text
        for mode in ("keyword", "semantic"):
            for label, query in (("case no", B["court_case_no"]), ("doc title", s["doc_title"]),
                                 ("doc text", " ".join(s["doc_text"].split()[:12]))):
                resp = http.get("/search", params={"q": query[:200], "mode": mode, "limit": 50}, headers=hdr(s[who]))
                ok = resp.status_code == 200
                body = resp.json() if ok else {}
                docs = {d["doc_id"] for d in body.get("documents", [])}
                cases_hit = {c["case_id"] for c in body.get("cases", [])}
                doc_cases = {d["case_id"] for d in body.get("documents", [])}
                r.check(f"{who} search[{mode}] by {label}: no doc/case of B",
                        ok and B["doc_id"] not in docs and B["case_id"] not in cases_hit and B["case_id"] not in doc_cases,
                        f"{resp.status_code} docs={sorted(docs)[:5]} cases={sorted(cases_hit)[:5]}")
        # positive control for search: client B finds its own doc by text
    for mode in ("keyword", "semantic"):
        resp = http.get("/search", params={"q": " ".join(s["doc_text"].split()[:12]), "mode": mode, "limit": 50},
                        headers=hdr(s["client_b"]))
        r.check(f"client_b search[{mode}] finds own doc (control)",
                resp.status_code == 200 and B["doc_id"] in {d["doc_id"] for d in resp.json()["documents"]},
                resp.text[:160])

    # re-analyse permissions on B's document
    for who, expected in (("client_b", 403), ("client_a", 403), ("lawyer_out", 404)):
        resp = http.post(f"/documents/{B['doc_id']}/reanalyze", headers=hdr(s[who]))
        r.check(f"reanalyze by {who} -> {expected}", resp.status_code == expected, f"{resp.status_code} {resp.text[:160]}")
    st = q("SELECT analysis_status::text AS s FROM document WHERE doc_id = %s", (B["doc_id"],))[0]["s"]
    r.check("refused re-analyses left the document unchanged (Done)", st == "Done", st)
    for who in ("lawyer_in", None):
        name = s[who] if who else admin_username()
        resp = http.post(f"/documents/{B['doc_id']}/reanalyze", headers=hdr(name))
        r.check(f"reanalyze by {who or 'admin'} -> 202", resp.status_code == 202, f"{resp.status_code} {resp.text[:160]}")
        # wait for it to finish before the next one (a run in progress refuses lawyers)
        import time
        for _ in range(120):
            if q("SELECT analysis_status::text AS s FROM document WHERE doc_id = %s", (B["doc_id"],))[0]["s"] in ("Done", "Failed"):
                break
            time.sleep(0.25)
    return r.done()


if __name__ == "__main__":
    sys.exit(main())
