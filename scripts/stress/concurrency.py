"""Concurrency and recovery checks against a running API (and the database as owner).

    python scripts/stress/concurrency.py uploads  [--n 40] [--workers 20]
    python scripts/stress/concurrency.py race     [--rounds 5]
    python scripts/stress/concurrency.py latesave
    python scripts/stress/concurrency.py stuck    --doc ID [--orphan]   # leave a run stuck in Processing
    python scripts/stress/concurrency.py verify-reclaim --doc ID --expect Done|Pending [--requester USER_ID]

uploads   N parallel uploads by different lawyers on their own (Lead) cases; every document must reach
          Done (or Failed with a reason) - none left Pending/Processing; reports upload->Done latency.
race      several users hammer POST /documents/{id}/reanalyze on one document at once, for a few rounds;
          afterwards: Done, no claim left, every saved analysis matches one Processing->Done transition,
          and refusals are clean 4xx.
latesave  claim-token guard, live: claim a run, admin re-queues, a second run claims; the first run's
          save is refused (P0001 "no longer current"), the second one's is accepted.
stuck     puts a document into Processing as a lawyer of its case (requester = that lawyer) and ages the
          run by 10 minutes; with --orphan the lawyer is then removed from the case.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
from psycopg.types.json import Jsonb

from common import Results, admin_username, client, hdr, owner_conn, q, summary, username_for, wait_api


def doc_state(doc_id: int) -> dict | None:
    rows = q("""SELECT analysis_status::text AS status, analysis_error, analysis_claim, embedding IS NOT NULL AS embedded,
                       (SELECT count(*) FROM nlp_analysis n WHERE n.doc_id = d.doc_id) AS analyses
                FROM document d WHERE doc_id = %s""", (doc_id,))
    return rows[0] if rows else None


# ------------------------------------------------------------------ uploads
def uploads(n: int, workers: int) -> int:
    r = Results(f"Concurrent uploads (n={n}, workers={workers})")
    cases = q("""SELECT c.case_id, a.lawyer_id FROM legal_case c JOIN case_assignment a ON a.case_id = c.case_id AND a.role = 'Lead'
                 WHERE c.status <> 'Closed' AND c.case_type IN ('Civil', 'Property')
                 ORDER BY a.lawyer_id, c.case_id""")
    by_lawyer: dict[int, int] = {}
    for c in cases:                                   # one case per lawyer -> many different users
        by_lawyer.setdefault(c["lawyer_id"], c["case_id"])
    pairs = list(by_lawyer.items())
    users = {lid: username_for(lawyer_id=lid) for lid, _ in pairs}
    heads = {lid: hdr(users[lid]) for lid, _ in pairs}   # log in up front, not inside the timed part
    print(f"  {len(pairs)} lawyers, one case each")
    text = ("LEGAL NOTICE\nTo,\nM/s Example Traders,\nBengaluru.\n\nUnder instructions from my client Ravi Kumar, "
            "aged about 45 years, you are hereby called upon to pay the outstanding sum of Rs. 2,50,000 under the "
            "agreement dated 01.06.2026 within 15 days of receipt of this notice, failing which my client shall "
            "initiate proceedings under Section 138 of the Negotiable Instruments Act, 1881.\n")
    results, lock = [], threading.Lock()

    def one(i: int):
        lid, cid = pairs[i % len(pairs)]
        http = client()
        t0 = time.perf_counter()
        resp = http.post(f"/cases/{cid}/documents", headers=heads[lid], data={"doc_type": "Legal Notice"},
                         files={"file": (f"stress_{i}.txt", (text + f"\nRef: STRESS/{i}/2026\n").encode(), "text/plain")})
        t_upload = time.perf_counter() - t0
        out = {"i": i, "status": resp.status_code, "t_upload": t_upload, "body": resp.text[:200]}
        if resp.status_code == 201:
            doc = resp.json()["doc_id"]
            out["doc"] = doc
            deadline = time.time() + 300
            while time.time() < deadline:
                s = doc_state(doc)
                if s and s["status"] in ("Done", "Failed") and (s["embedded"] or s["status"] == "Failed"):
                    out.update(final=s["status"], error=s["analysis_error"], t_done=time.perf_counter() - t0)
                    break
                time.sleep(0.05)
            else:
                out.update(final=(doc_state(doc) or {}).get("status", "missing"), t_done=None)
        with lock:
            results.append(out)

    t0 = time.perf_counter()
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, range(n)))
    wall = time.perf_counter() - t0
    ok = [x for x in results if x["status"] == 201]
    r.check(f"all {n} uploads accepted (201)", len(ok) == n, str({x["status"] for x in results}))
    finals = {}
    for x in ok:
        finals[x.get("final")] = finals.get(x.get("final"), 0) + 1
    r.check("every document reached Done", finals.get("Done", 0) == len(ok), str(finals))
    failed = [x for x in ok if x.get("final") == "Failed"]
    r.check("Failed ones carry a reason", all(x.get("error") for x in failed), str(failed[:2]))
    ids = [x["doc"] for x in ok]
    stuck = q("SELECT count(*) AS n FROM document WHERE doc_id = ANY(%s) AND analysis_status IN ('Pending', 'Processing')", (ids,))[0]["n"]
    r.check("none left Pending/Processing", stuck == 0, str(stuck))
    print(f"  wall time {wall:.1f}s; upload request: {summary([x['t_upload'] for x in ok])}")
    print(f"  upload -> Done (incl. embedding): {summary([x['t_done'] for x in ok if x.get('t_done')])}")
    return r.done()


# ------------------------------------------------------------------ re-analyse race
def race(rounds: int) -> int:
    r = Results(f"Re-analyse race ({rounds} rounds)")
    row = q("""SELECT d.doc_id, d.case_id FROM document d
               WHERE d.analysis_status = 'Done' AND (SELECT count(*) FROM case_assignment a WHERE a.case_id = d.case_id) >= 2
               ORDER BY d.doc_id LIMIT 1""")[0]
    doc, cid = row["doc_id"], row["case_id"]
    lawyers = [username_for(lawyer_id=x["lawyer_id"])
               for x in q("SELECT lawyer_id FROM case_assignment WHERE case_id = %s ORDER BY lawyer_id", (cid,))]
    callers = [admin_username()] * 2 + lawyers * 2
    heads = [hdr(u) for u in callers]
    before = doc_state(doc)
    t_start = time.time()
    print(f"  document {doc} (case {cid}); {len(callers)} concurrent callers per round: admin x2 + {len(lawyers)} lawyers x2")
    codes: dict[int, int] = {}
    bad = []
    for _ in range(rounds):
        barrier = threading.Barrier(len(heads))

        def hit(h):
            http = client()
            barrier.wait()
            resp = http.post(f"/documents/{doc}/reanalyze", headers=h)
            return resp

        with ThreadPoolExecutor(len(heads)) as ex:
            for resp in ex.map(hit, heads):
                codes[resp.status_code] = codes.get(resp.status_code, 0) + 1
                if resp.status_code not in (202, 422):
                    bad.append(resp.text[:200])
                elif resp.status_code == 422 and "being analysed" not in resp.text:
                    bad.append(resp.text[:200])
        time.sleep(0.3)
    print(f"  response codes: {codes}")
    r.check("only 202 or 422 'being analysed right now' (never 5xx)", not bad, str(bad[:3]))
    deadline = time.time() + 120
    while time.time() < deadline:
        s = doc_state(doc)
        if s["status"] in ("Done", "Failed"):
            break
        time.sleep(0.25)
    time.sleep(2)                                     # let any late worker finish / be discarded
    s = doc_state(doc)
    r.check("final status Done", s["status"] == "Done", str(s))
    r.check("no claim token left", s["analysis_claim"] is None, str(s["analysis_claim"]))
    new = s["analyses"] - before["analyses"]
    trans = q("""SELECT count(*) FILTER (WHERE old_data->>'analysis_status' = 'Processing' AND new_data->>'analysis_status' = 'Done') AS done,
                        count(*) FILTER (WHERE old_data->>'analysis_status' = 'Pending' AND new_data->>'analysis_status' = 'Processing') AS claims,
                        count(*) FILTER (WHERE old_data->>'analysis_status' = 'Processing' AND new_data->>'analysis_status' = 'Pending') AS requeues
                 FROM audit_log WHERE table_name = 'document' AND row_pk->>'doc_id' = %s AND changed_at >= to_timestamp(%s)""",
              (str(doc), t_start))[0]
    print(f"  new analyses {new}; audit: claims {trans['claims']}, Processing->Done {trans['done']}, admin re-queues {trans['requeues']}")
    r.check("one saved analysis per completed run (analyses == Processing->Done)", new == trans["done"], f"{new} vs {trans['done']}")
    r.check("every claim ended in Done or an admin re-queue", trans["claims"] == trans["done"] + trans["requeues"], str(trans))
    dup = q("SELECT analysis_no, count(*) FROM nlp_analysis WHERE doc_id = %s GROUP BY 1 HAVING count(*) > 1", (doc,))
    r.check("analysis numbers unique", not dup, str(dup))
    return r.done()


# ------------------------------------------------------------------ late save, live
def latesave() -> int:
    r = Results("Claim-token guard (live database)")
    doc = q("SELECT doc_id FROM document WHERE analysis_status = 'Done' ORDER BY doc_id DESC LIMIT 1")[0]["doc_id"]
    admin_id = q("SELECT user_id FROM app_user WHERE username = %s", (admin_username(),))[0]["user_id"]
    with owner_conn() as c:
        def tx(sql, params=()):
            with c.transaction():
                c.execute("SELECT set_app_context('admin', %s)", (admin_id,))
                return c.execute(sql, params).fetchone()
        tx("SELECT request_reanalysis(%s)", (doc,))
        claim1 = list(tx("SELECT start_document_analysis(%s) AS c", (doc,)).values())[0]
        tx("SELECT request_reanalysis(%s)", (doc,))                # admin re-queues the running run
        claim2 = list(tx("SELECT start_document_analysis(%s) AS c", (doc,)).values())[0]
        r.check("two different claim tokens", claim1 and claim2 and claim1 != claim2)
        # a real extractor result for the save calls
        sys.path.insert(0, str(__import__("common").ROOT))
        from nlp.extract import analyse, model_version
        text = q("SELECT content_text, upload_date, app_today() AS today FROM document WHERE doc_id = %s", (doc,))[0]
        res = analyse(text["content_text"], text["today"], received_on=text["upload_date"])
        try:
            tx("SELECT save_nlp_analysis(%s, %s, %s, %s)", (doc, claim1, model_version(), Jsonb(res)))
            r.check("late save of the re-queued run is refused", False, "accepted!")
        except psycopg.errors.RaiseException as e:
            r.check("late save of the re-queued run is refused (P0001 'no longer current')",
                    "no longer current" in e.diag.message_primary, e.diag.message_primary)
        try:
            tx("SELECT fail_document_analysis(%s, %s, 'late')", (doc, claim1))
            r.check("late fail of the re-queued run is refused", False, "accepted!")
        except psycopg.errors.RaiseException:
            r.check("late fail of the re-queued run is refused", True)
        tx("SELECT save_nlp_analysis(%s, %s, %s, %s)", (doc, claim2, model_version(), Jsonb(res)))
        s = doc_state(doc)
        r.check("current run's save accepted -> Done, claim cleared", s["status"] == "Done" and s["analysis_claim"] is None, str(s))
    return r.done()


# ------------------------------------------------------------------ stuck runs
def stuck(doc: int, orphan: bool) -> int:
    r = Results(f"Make document {doc} stuck in Processing" + (" (orphaned requester)" if orphan else ""))
    case_id = q("SELECT case_id FROM document WHERE doc_id = %s", (doc,))[0]["case_id"]
    who = q("""SELECT a.lawyer_id, a.role::text AS role, u.user_id FROM case_assignment a JOIN app_user u USING (lawyer_id)
               WHERE a.case_id = %s ORDER BY (a.role::text = 'Lead') , a.lawyer_id LIMIT 1""", (case_id,))[0]
    with owner_conn() as c:
        with c.transaction():
            c.execute("SELECT set_app_context('lawyer', %s, %s)", (who["user_id"], who["lawyer_id"]))
            c.execute("SELECT request_reanalysis(%s)", (doc,))
            c.execute("SELECT start_document_analysis(%s)", (doc,))
            c.execute("UPDATE document SET analysis_started_at = now() - interval '10 minutes' WHERE doc_id = %s", (doc,))
        if orphan:
            c.execute("DELETE FROM case_assignment WHERE case_id = %s AND lawyer_id = %s", (case_id, who["lawyer_id"]))
    s = q("SELECT analysis_status::text AS s, analysis_requested_by AS req, analysis_started_at < now() - interval '9 minutes' AS aged "
          "FROM document WHERE doc_id = %s", (doc,))[0]
    r.check("Processing, aged, requester = that lawyer",
            s["s"] == "Processing" and s["aged"] and s["req"] == who["user_id"], str(s))
    print(f"  requester user_id={who['user_id']} lawyer_id={who['lawyer_id']} ({who['role']}) case {case_id}"
          + ("; REMOVED from the case" if orphan else ""))
    return r.done()


def verify_reclaim(doc: int, expect: str, requester: int | None) -> int:
    r = Results(f"Reclaim outcome for document {doc}")
    s = doc_state(doc)
    r.check(f"status {expect}", s["status"] == expect, str(s))
    if requester is not None and expect == "Done":
        last = q("""SELECT changed_by FROM audit_log WHERE table_name = 'document' AND row_pk->>'doc_id' = %s
                    AND old_data->>'analysis_status' = 'Processing' AND new_data->>'analysis_status' = 'Done'
                    ORDER BY audit_id DESC LIMIT 1""", (str(doc),))
        r.check(f"re-run saved as the original requester (user {requester})", last and str(last[0]["changed_by"]) == str(requester), str(last))
    return r.done()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["uploads", "race", "latesave", "stuck", "verify-reclaim"])
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--workers", type=int, default=20)
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--doc", type=int)
    ap.add_argument("--orphan", action="store_true")
    ap.add_argument("--expect", default="Done")
    ap.add_argument("--requester", type=int)
    a = ap.parse_args()
    if a.cmd in ("uploads", "race"):
        wait_api()
    return {"uploads": lambda: uploads(a.n, a.workers), "race": lambda: race(a.rounds), "latesave": latesave,
            "stuck": lambda: stuck(a.doc, a.orphan),
            "verify-reclaim": lambda: verify_reclaim(a.doc, a.expect, a.requester)}[a.cmd]()


if __name__ == "__main__":
    sys.exit(main())
