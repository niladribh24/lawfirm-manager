"""Mixed read load against a running API: case list, case detail, insights, deadlines, dashboard and
/search in both modes, spread over admin / lawyer / client tokens. Reports p50/p95/max per endpoint
and any non-2xx.

    python scripts/stress/read_load.py [--n 400] [--concurrency 10]
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from common import Results, admin_username, client, hdr, q, summary, username_for, wait_api

QUERIES = ["lease agreement", "contract for renting commercial premises", "bail application", "sale deed Bengaluru",
           "Section 420 IPC", "police record of a reported crime", "arbitration clause", "legal notice payment"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--concurrency", type=int, default=10)
    a = ap.parse_args()
    wait_api()
    random.seed(7)
    lawyer_id = q("SELECT lawyer_id FROM case_assignment GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")[0]["lawyer_id"]
    client_id = q("SELECT client_id FROM legal_case GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")[0]["client_id"]
    users = {"admin": admin_username(), "lawyer": username_for(lawyer_id=lawyer_id), "client": username_for(client_id=client_id)}
    heads = {k: hdr(v) for k, v in users.items()}
    visible = {"admin": [r["case_id"] for r in q("SELECT case_id FROM legal_case")],
               "lawyer": [r["case_id"] for r in q("SELECT case_id FROM case_assignment WHERE lawyer_id = %s", (lawyer_id,))],
               "client": [r["case_id"] for r in q("SELECT case_id FROM legal_case WHERE client_id = %s", (client_id,))]}

    def make(i: int):
        role = random.choice(list(users))
        cid = random.choice(visible[role])
        kind = random.choice(["cases", "case", "insights", "deadlines", "dashboard", "search_kw", "search_sem"])
        path, params = {
            "cases": ("/cases", {"size": 20}),
            "case": (f"/cases/{cid}", None),
            "insights": (f"/cases/{cid}/insights", None),
            "deadlines": ("/reports/deadlines", {"size": 50}),
            "dashboard": ("/reports/dashboard", None),
            "search_kw": ("/search", {"q": random.choice(QUERIES), "mode": "keyword", "limit": 20}),
            "search_sem": ("/search", {"q": random.choice(QUERIES), "mode": "semantic", "limit": 20}),
        }[kind]
        return kind, role, path, params

    plan = [make(i) for i in range(a.n)]
    lat, errors = defaultdict(list), []

    def run(item):
        kind, role, path, params = item
        http = client()
        t0 = time.perf_counter()
        resp = http.get(path, params=params, headers=heads[role])
        dt = time.perf_counter() - t0
        return kind, role, resp.status_code, dt, resp.text[:120]

    t0 = time.perf_counter()
    with ThreadPoolExecutor(a.concurrency) as ex:
        for kind, role, code, dt, body in ex.map(run, plan):
            lat[kind].append(dt)
            lat["ALL"].append(dt)
            if code != 200:
                errors.append((kind, role, code, body))
    wall = time.perf_counter() - t0
    r = Results(f"Read load (n={a.n}, concurrency={a.concurrency})")
    for kind in sorted(lat):
        print(f"  {kind:11} {summary(lat[kind])}")
    print(f"  wall {wall:.1f}s, throughput {a.n / wall:.1f} req/s")
    r.check("no errors", not errors, str(errors[:5]))
    return r.done()


if __name__ == "__main__":
    sys.exit(main())
