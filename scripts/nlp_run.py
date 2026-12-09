"""Analyse every Pending document (`make nlp-run`), or re-analyse chosen ones.

    python scripts/nlp_run.py                 # all Pending documents
    python scripts/nlp_run.py --doc 12 40     # re-queue these (Done/Failed -> Pending) and analyse them
    python scripts/nlp_run.py --limit 10

First reclaims documents stuck in Processing for longer than NLP_STALE_MINUTES (default 5; a worker
died mid-run), moves them back to Pending and analyses each one again as the user who queued it
(document.analysis_requested_by; the NLP_RUN_AS admin if that user is disabled now or unknown).
A reclaimed document its requester can no longer write (e.g. unassigned from the case) stays
Pending and is picked up by the admin pass below.

Connects as app_api (never the owner) and acts as an admin login, NLP_RUN_AS in .env
(default admin.office): every write goes through set_app_context() + the SECURITY DEFINER
functions in db/07_nlp_search.sql, and is audited under that admin's user id.
"""
from __future__ import annotations

import argparse
import sys
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "api")]

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.analysis import requester_or  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.deps import set_context  # noqa: E402
from app.security import TokenUser  # noqa: E402
from nlp.embeddings import index_document  # noqa: E402
from nlp.extract import model_version  # noqa: E402
from nlp.jobs import reclaim_stale, run_document, run_pending  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--doc", type=int, nargs="+", help="re-analyse these document ids")
    ap.add_argument("--limit", type=int, help="at most this many Pending documents")
    ap.add_argument("--index-only", action="store_true", help="backfill missing search embeddings")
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

    if args.index_only:
        with closing(conn):
            with conn.transaction():
                ctx(conn)
                documents = conn.execute(
                    "SELECT doc_id, content_text FROM document d WHERE btrim(content_text) <> '' "
                    "AND NOT EXISTS (SELECT 1 FROM document_chunk ch WHERE ch.doc_id = d.doc_id) ORDER BY doc_id"
                ).fetchall()
            indexed = sum(index_document(conn, ctx, d["doc_id"], d["content_text"]) for d in documents)
        print(f"{indexed} document(s) indexed")
        return 0

    print(f"extractor {model_version()} as {user.username}")
    t0 = time.perf_counter()
    reclaimed = reclaim_stale(conn, ctx, args.stale_minutes)
    if reclaimed:
        print(f"reclaimed {len(reclaimed)} document(s) stuck in Processing > {args.stale_minutes} min: "
              f"{[r['doc_id'] for r in reclaimed]}")
    counts = {"Done": 0, "Failed": 0, "skipped": 0, "discarded": 0}
    for row in reclaimed:
        who = requester_or(row, user)
        try:
            s = run_document(conn, lambda c, u=who: set_context(c, u), row["doc_id"])
            counts[s] += 1
        except psycopg.errors.RaiseException as exc:       # requester lost access: admin pass below
            s = f"left Pending ({exc.diag.message_primary})"
        print(f"  document {row['doc_id']} as {who.username}: {s}")
    if args.doc:
        for d in args.doc:
            with conn.transaction():
                ctx(conn)
                conn.execute("SELECT request_reanalysis(%s)", (d,))
            s = run_document(conn, ctx, d)
            counts[s] += 1
            print(f"  document {d}: {s}")
    else:
        for k, n in run_pending(conn, ctx, args.limit,
                                progress=lambda d, s: print(f"  document {d}: {s}") if s != "Done" else None).items():
            counts[k] += n
    print(f"done in {time.perf_counter() - t0:.1f}s: {counts['Done']} analysed, {counts['Failed']} failed, "
          f"{counts['skipped']} skipped" + (f", {counts['discarded']} discarded" if counts["discarded"] else ""))
    return 1 if counts["Failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
