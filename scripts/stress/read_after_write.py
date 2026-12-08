"""B3 check: a document must be readable the moment its upload returns 201, and a re-analyse must
show Pending the moment it returns 202 (the API commits before it responds).

    python scripts/stress/read_after_write.py [--n 15] [--case 26]

Each round: upload a small .txt as the case's Lead lawyer, then immediately GET /documents/{id}
(no wait); then, once it is Done, POST /reanalyze and immediately GET it again. Before the B3 fix
about 1 in 4 immediate reads after an upload gave 404.
"""
from __future__ import annotations

import argparse
import time

import httpx

from common import BASE, Results, hdr, q, wait_api


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--case", type=int, default=26)
    a = ap.parse_args()
    wait_api()
    lead = q("""SELECT u.username FROM case_assignment ca JOIN app_user u USING (lawyer_id)
                WHERE ca.case_id = %s AND ca.role = 'Lead'""", (a.case,))[0]["username"]
    h = hdr(lead)
    r = Results(f"Read after write (n={a.n}, case {a.case})")
    upload_misses, reanalyse_misses, ids = 0, 0, []
    with httpx.Client(base_url=BASE, timeout=60) as http:
        for i in range(a.n):
            up = http.post(f"/cases/{a.case}/documents", headers=h, data={"doc_type": "Legal Notice"},
                           files={"file": (f"raw_probe_{i}.txt", f"LEGAL NOTICE {i}. Pay within 15 days.".encode(), "text/plain")})
            assert up.status_code == 201, up.text
            doc_id = up.json()["doc_id"]
            ids.append(doc_id)
            got = http.get(f"/documents/{doc_id}", headers=h)          # immediately, no sleep
            if got.status_code != 200:
                upload_misses += 1
                print(f"  upload {doc_id}: immediate GET -> {got.status_code}")
        for doc_id in ids:                                              # wait for Done, then re-analyse
            t0 = time.time()
            while http.get(f"/documents/{doc_id}", headers=h).json()["analysis_status"] not in ("Done", "Failed"):
                if time.time() - t0 > 120:
                    raise SystemExit(f"document {doc_id} not analysed within 120 s")
                time.sleep(0.2)
            re = http.post(f"/documents/{doc_id}/reanalyze", headers=h)
            assert re.status_code == 202, re.text
            st = http.get(f"/documents/{doc_id}", headers=h).json()["analysis_status"]
            if st not in ("Pending", "Processing"):          # the old 'Done' here = Pending not committed yet
                reanalyse_misses += 1
                print(f"  reanalyse {doc_id}: immediate GET status {st}")
    r.check(f"every upload readable immediately after its 201 ({a.n - upload_misses}/{a.n})", upload_misses == 0)
    r.check(f"every re-analyse visible immediately after its 202 ({a.n - reanalyse_misses}/{a.n})", reanalyse_misses == 0)
    return r.done()


if __name__ == "__main__":
    raise SystemExit(main())
