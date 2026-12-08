"""Runs the NLP extractor (nlp/) for a document after an upload or a re-analyse request.

Ordering: the upload and re-analyse routes use Depends(get_db, scope="function"), so their
transaction COMMITs when the route returns, before the response is sent and before FastAPI runs the
background task (with the default "request" scope the commit would come after both). The
background task then only hands the job to a small worker pool and returns, so the analysis never
holds a request's connection. The worker's brief retry on "not found" is kept as a safety net.

Whose context: the worker runs with the REQUESTING user's context (the uploader, or whoever pressed
Re-analyse), never an admin's. start_document_analysis() / save_nlp_analysis() re-check in the
database that this user may write the document's case, so a lawyer cannot analyse other cases'
documents even if this layer were bypassed.

At API startup (lifespan), start_workers():
  * loads the spaCy and the embedding model once in this process, on the worker pool (the API is serving meanwhile;
    a job submitted during the load simply waits for it);
  * reclaims documents stuck in Processing for longer than NLP_STALE_MINUTES (a worker that died
    with the previous API process; the reclaim itself runs as the NLP_RUN_AS admin) and re-queues
    each one as the user who queued it (document.analysis_requested_by). Only if that user has been
    disabled since, or is unknown (seeded rows), does the re-run use the NLP_RUN_AS admin.
    The old run's claim token is void, so if that worker is somehow still alive, its late save is
    refused by the database and discarded (nlp/jobs.py).
"""
from __future__ import annotations

import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from .config import PROJECT_ROOT, get_settings
from .db import get_pool
from .deps import set_context
from .security import TokenUser

if str(PROJECT_ROOT) not in sys.path:          # nlp/ lives next to api/
    sys.path.append(str(PROJECT_ROOT))

log = logging.getLogger("legal_cms.analysis")
_workers: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    global _workers
    if _workers is None:
        _workers = ThreadPoolExecutor(max_workers=get_settings().nlp_workers, thread_name_prefix="nlp")
    return _workers


def start_workers() -> None:
    """Lifespan startup: warm the model, then sweep stale runs (both on the pool, non-blocking)."""
    if not get_settings().nlp_on_upload:
        return
    _pool().submit(_warm_up)
    _pool().submit(sweep_stale)


def stop_workers() -> None:
    global _workers
    if _workers is not None:
        _workers.shutdown(wait=False, cancel_futures=True)
        _workers = None


def _warm_up() -> None:
    t0 = time.perf_counter()
    from nlp.extract import load_model
    load_model()
    log.info("spaCy model loaded in %.1fs", time.perf_counter() - t0)
    # the semantic search model too, so the first /search?mode=semantic does not wait ~10 s for it
    t0 = time.perf_counter()
    try:
        from nlp import embeddings
        embeddings.embed("warm-up")
        log.info("embedding model loaded in %.1fs", time.perf_counter() - t0)
    except Exception:
        log.exception("embedding model could not be loaded at startup; semantic search will retry on first use")


def run_as_admin() -> TokenUser | None:
    """The NLP_RUN_AS login (an active admin), for the startup sweep."""
    username = get_settings().nlp_run_as
    with get_pool().connection() as conn, conn.transaction():
        u = conn.execute("SELECT * FROM api_auth_lookup(%s)", (username,)).fetchone()
    if not u or u["role"] != "admin" or not u["is_active"]:
        log.error("NLP_RUN_AS=%s is not an active admin login; stale analyses are not reclaimed", username)
        return None
    return TokenUser(user_id=u["user_id"], username=u["username"], role="admin", lawyer_id=None, client_id=None)


def requester_or(row: dict, fallback: TokenUser) -> TokenUser:
    """The user who queued a reclaimed document (a reclaim_stale() row), or `fallback` if that user
    is disabled now or unknown."""
    if row.get("requested_by") is None or not row.get("requester_active"):
        return fallback
    return TokenUser(user_id=row["requested_by"], username=row["requester_username"], role=row["requester_role"],
                     lawyer_id=row["requester_lawyer_id"], client_id=row["requester_client_id"])


def sweep_stale() -> list[int]:
    """Reclaim runs stuck in Processing (> NLP_STALE_MINUTES) and analyse each again as its requester."""
    from nlp.jobs import reclaim_stale

    try:
        admin = run_as_admin()
        if admin is None:
            return []
        with get_pool().connection() as conn:
            rows = reclaim_stale(conn, lambda c: set_context(c, admin), get_settings().nlp_stale_minutes)
    except Exception:
        log.exception("startup sweep of stale analyses failed")
        return []
    for row in rows:
        who = requester_or(row, admin)
        if who is admin and row.get("requested_by") is not None:
            log.warning("document %s was queued by %s, who is disabled now; re-running it as %s",
                        row["doc_id"], row["requester_username"], admin.username)
        _pool().submit(_analyse, who, row["doc_id"])
    return [r["doc_id"] for r in rows]


def analyse_in_background(user: TokenUser, doc_id: int) -> None:
    """FastAPI background task: queue the analysis as `user` and return at once (see the docstring)."""
    if get_settings().nlp_on_upload:
        _pool().submit(_analyse, user, doc_id)


def _analyse(user: TokenUser, doc_id: int, attempts: int = 6) -> None:
    from nlp.jobs import run_document

    for i in range(attempts):
        try:
            t0 = time.perf_counter()
            with get_pool().connection() as conn:
                status = run_document(conn, lambda c: set_context(c, user), doc_id)
            log.info("document %s analysis as %s: %s (%.2fs)", doc_id, user.username, status,
                     time.perf_counter() - t0)             # skipped = not Pending (another worker has it)
            return
        except Exception as exc:               # e.g. "Document N not found"; safety net, the upload commits first (B3)
            log.warning("analysis of document %s, attempt %s: %s", doc_id, i + 1, exc.__class__.__name__)
        time.sleep(0.25 * (i + 1))
    log.error("document %s was not analysed after %s attempts; it stays Pending for `make nlp-run`",
              doc_id, attempts)
