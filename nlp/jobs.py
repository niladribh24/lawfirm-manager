"""Runs the extractor for documents through the database's write functions (db/07_nlp_search.sql).

Each document takes three short transactions, every one opened with the caller's app context:

    1. start_document_analysis(doc)       Pending -> Processing; returns this run's claim token
       + read content_text, upload_date      (NULL if the document was not Pending: someone else has it)
         and app_today()
    2. analyse() in Python                no transaction held while spaCy runs
    3. save_nlp_analysis(doc, claim, version, json)   new analysis_no, Processing -> Done
       or fail_document_analysis(doc, claim, error)   Processing -> Failed with the message

Step 3 succeeds only while the document is still Processing under the same claim token. If the run
was reclaimed as stale (or an admin re-queued it) meanwhile, the database refuses with P0001; the
worker logs that and discards its result ('discarded'), leaving the newer run alone.

Used by scripts/nlp_run.py (`make nlp-run`, admin context) and by the API after an upload or a
re-analyse request (the requesting user's own context, so a lawyer can only analyse documents of
their own cases: _nlp_document_for_write() checks _case_writable() for that context).

A worker that dies mid-run leaves its document in Processing. reclaim_stale() (admin) moves runs
older than NLP_STALE_MINUTES back to Pending and returns who queued each one; `make nlp-run` and the
API's startup sweep call it and analyse each reclaimed document again as that user.
"""
from __future__ import annotations

import logging
from collections.abc import Callable

from psycopg import Connection, errors as pgerr
from psycopg.types.json import Jsonb

from .embeddings import index_document
from .extract import analyse, model_version

log = logging.getLogger("legal_cms.nlp")

SetContext = Callable[[Connection], None]


def _scalar(conn: Connection, sql: str, params=None):
    row = conn.execute(sql, params).fetchone()
    if row is None:
        return None
    return next(iter(row.values())) if isinstance(row, dict) else row[0]


def run_document(conn: Connection, set_context: SetContext, doc_id: int) -> str:
    """Analyse one Pending document.

    Returns 'Done', 'Failed', 'skipped' (it was not Pending) or 'discarded' (the run was reclaimed
    or re-queued before it could save; the result was thrown away).
    """
    with conn.transaction():
        set_context(conn)
        claim = _scalar(conn, "SELECT start_document_analysis(%s)", (doc_id,))
        if claim is None:
            return "skipped"
        row = conn.execute("SELECT content_text, upload_date, app_today() AS today FROM document WHERE doc_id = %s",
                           (doc_id,)).fetchone()
    text, uploaded, today = (row["content_text"], row["upload_date"], row["today"]) if isinstance(row, dict) else row

    try:
        result = analyse(text, today, received_on=uploaded)
        version = model_version()
    except Exception as exc:                                   # extractor bug or bad text: record it
        log.exception("analysis of document %s failed", doc_id)
        return _fail(conn, set_context, doc_id, claim, f"{type(exc).__name__}: {exc}")

    try:
        with conn.transaction():
            set_context(conn)
            if not _claim_is_current(conn, doc_id, claim):
                return _discard(doc_id, claim)
            conn.execute("SELECT save_nlp_analysis(%s, %s, %s, %s)", (doc_id, claim, version, Jsonb(result)))
    except pgerr.Error as exc:                                 # the database rejected the result
        msg = exc.diag.message_primary or str(exc)
        log.error("saving the analysis of document %s was rejected: %s", doc_id, msg)
        return _fail(conn, set_context, doc_id, claim, f"Rejected by the database: {msg}")

    try:
        index_document(conn, set_context, doc_id, text)
    except Exception:
        log.exception("embedding of document %s failed; retry with make search-index", doc_id)
    return "Done"


def _claim_is_current(conn: Connection, doc_id: int, claim) -> bool:
    """Checked under the same row lock save_nlp_analysis() takes, so the answer cannot change before
    the save. (The database enforces this anyway; checking first lets us tell 'lost the run' apart
    from 'the result was rejected' without parsing error messages.)"""
    return bool(_scalar(conn, "SELECT analysis_claim IS NOT DISTINCT FROM %s FROM document "
                              "WHERE doc_id = %s FOR UPDATE", (claim, doc_id)))


def _discard(doc_id: int, claim) -> str:
    log.warning("analysis run %s of document %s was reclaimed or re-queued while it ran; result discarded",
                claim, doc_id)
    return "discarded"


def _fail(conn: Connection, set_context: SetContext, doc_id: int, claim, message: str) -> str:
    with conn.transaction():
        set_context(conn)
        if not _claim_is_current(conn, doc_id, claim):
            return _discard(doc_id, claim)
        conn.execute("SELECT fail_document_analysis(%s, %s, %s)", (doc_id, claim, message[:2000]))
    return "Failed"


def reclaim_stale(conn: Connection, set_context: SetContext, minutes: int) -> list[dict]:
    """Processing for longer than `minutes` -> Pending (needs an admin context).

    Returns one dict per reclaimed document, in doc_id order: doc_id, requested_by and the requester's
    requester_username / requester_role / requester_lawyer_id / requester_client_id / requester_active.
    """
    with conn.transaction():
        set_context(conn)
        cur = conn.execute("SELECT * FROM reclaim_stale_analyses(%s)", (minutes,))
        cols = [c.name for c in cur.description]
        rows = [r if isinstance(r, dict) else dict(zip(cols, r)) for r in cur.fetchall()]
    if rows:
        log.warning("reclaimed %s stale analysis run(s) (Processing > %s min): %s", len(rows), minutes,
                    [r["doc_id"] for r in rows])
    return rows


def pending_ids(conn: Connection, set_context: SetContext, limit: int | None = None) -> list[int]:
    with conn.transaction():
        set_context(conn)
        rows = conn.execute("SELECT doc_id FROM document WHERE analysis_status = 'Pending' ORDER BY doc_id LIMIT %s",
                            (limit,)).fetchall()
    return [r["doc_id"] if isinstance(r, dict) else r[0] for r in rows]


def run_pending(conn: Connection, set_context: SetContext, limit: int | None = None,
                progress: Callable[[int, str], None] | None = None) -> dict[str, int]:
    """Every Pending document (that the context may write), in doc_id order."""
    counts = {"Done": 0, "Failed": 0, "skipped": 0, "discarded": 0}
    for doc_id in pending_ids(conn, set_context, limit):
        status = run_document(conn, set_context, doc_id)
        counts[status] += 1
        if progress:
            progress(doc_id, status)
    return counts
