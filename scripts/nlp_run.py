"""Analyse every Pending document (`make nlp-run`), or re-analyse chosen ones.

    python scripts/nlp_run.py                 # all Pending documents
    python scripts/nlp_run.py --doc 12 40     # re-queue these (Done/Failed -> Pending) and analyse them
    python scripts/nlp_run.py --limit 10

First reclaims documents stuck in Processing for longer than NLP_STALE_MINUTES (default 5; a worker
died mid-run) and moves them back to Pending, so this run picks them up.

Connects as app_api (never the owner) and acts as an admin login, NLP_RUN_AS in .env
(default admin.office): every write goes through set_app_context() + the SECURITY DEFINER
functions in db/07_nlp_search.sql, and is audited under that admin's user id.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "api")]

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.deps import set_context  # noqa: E402
from app.security import TokenUser  # noqa: E402
from nlp.extract import model_version  # noqa: E402
from nlp.jobs import reclaim_stale, run_document, run_pending  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--doc", type=int, nargs="+", help="re-analyse these document ids")
    ap.add_argument("--limit", type=int, help="at most this many Pending documents")
    ap.add_argument("--stale-minutes", type=int, default=get_settings().nlp_stale_minutes,
                    help="reclaim Processing runs older than this (default: NLP_STALE_MINUTES or 5)")
    ap.add_argument("--as-user", default=get_settings().nlp_run_as,
                    help="admin username whose context the run uses (default: NLP_RUN_AS or admin.office)")
    args = ap.parse_args()

    conn = psycopg.connect(get_settings().conninfo, autocommit=True, row_factory=dict_row)
    u = conn.execute("SELECT * FROM api_auth_lookup(%s)", (args.as_user,)).fetchone()
    if not u or u["role"] != "admin" or not u["is_active"]:
        print(f"'{args.as_user}' is not an active admin login; set NLP_RUN_AS in .env", file=sys.stderr)
        return 2
    user = TokenUser(user_id=u["user_id"], username=u["username"], role="admin", lawyer_id=None, client_id=None)
    ctx = lambda c: set_context(c, user)  # noqa: E731

    print(f"extractor {model_version()} as {user.username}")
    t0 = time.perf_counter()
    reclaimed = reclaim_stale(conn, ctx, args.stale_minutes)
    if reclaimed:
        print(f"reclaimed {len(reclaimed)} document(s) stuck in Processing > {args.stale_minutes} min: {reclaimed}")
    if args.doc:
        counts = {"Done": 0, "Failed": 0, "skipped": 0}
        for d in args.doc:
            with conn.transaction():
                ctx(conn)
                conn.execute("SELECT request_reanalysis(%s)", (d,))
            s = run_document(conn, ctx, d)
            counts[s] += 1
            print(f"  document {d}: {s}")
    else:
        counts = run_pending(conn, ctx, args.limit,
                             progress=lambda d, s: print(f"  document {d}: {s}") if s != "Done" else None)
    print(f"done in {time.perf_counter() - t0:.1f}s: {counts['Done']} analysed, {counts['Failed']} failed, "
          f"{counts['skipped']} skipped")
    return 1 if counts["Failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
