"""Runs the extractor for documents through the database's write functions (db/07_nlp_search.sql).

Each document takes three short transactions, every one opened with the caller's app context:

    1. start_document_analysis(doc)       Pending -> Processing  (returns false if someone else has it)
       + read content_text, upload_date and app_today()
    2. analyse() in Python                no transaction held while spaCy runs
    3. save_nlp_analysis(doc, version, json)   new analysis_no, Processing -> Done
       or fail_document_analysis(doc, error)   Processing -> Failed with the message

Used by scripts/nlp_run.py (`make nlp-run`, admin context) and by the API after an upload or a
re-analyse request (the requesting user's own context, so a lawyer can only analyse documents of
their own cases: _nlp_document_for_write() checks _case_writable() for that context).

A worker that dies mid-run leaves its document in Processing. reclaim_stale() (admin) moves runs
older than NLP_STALE_MINUTES back to Pending; `make nlp-run` and the API's startup sweep call it.
"""
from __future__ import annotations

import logging
from collections.abc import Callable

from psycopg import Connection, errors as pgerr
from psycopg.types.json import Jsonb

from .extract import analyse, model_version

log = logging.getLogger("legal_cms.nlp")

SetContext = Callable[[Connection], None]


def _scalar(conn: Connection, sql: str, params=None):
    row = conn.execute(sql, params).fetchone()
    if row is None:
        return None
    return next(iter(row.values())) if isinstance(row, dict) else row[0]


def run_document(conn: Connection, set_context: SetContext, doc_id: int) -> str:
    """Analyse one Pending document. Returns 'Done', 'Failed' or 'skipped' (it was not Pending)."""
    with conn.transaction():
        set_context(conn)
        if not _scalar(conn, "SELECT start_document_analysis(%s)", (doc_id,)):
            return "skipped"
        row = conn.execute("SELECT content_text, upload_date, app_today() AS today FROM document WHERE doc_id = %s",
                           (doc_id,)).fetchone()
    text, uploaded, today = (row["content_text"], row["upload_date"], row["today"]) if isinstance(row, dict) else row

    try:
        result = analyse(text, today, received_on=uploaded)
        version = model_version()
    except Exception as exc:                                   # extractor bug or bad text: record it
        log.exception("analysis of document %s failed", doc_id)
        return _fail(conn, set_context, doc_id, f"{type(exc).__name__}: {exc}")

    try:
        with conn.transaction():
            set_context(conn)
            conn.execute("SELECT save_nlp_analysis(%s, %s, %s)", (doc_id, version, Jsonb(result)))
        return "Done"
    except pgerr.Error as exc:                                 # the database rejected the result
        msg = exc.diag.message_primary or str(exc)
        log.error("saving the analysis of document %s was rejected: %s", doc_id, msg)
        return _fail(conn, set_context, doc_id, f"Rejected by the database: {msg}")


def _fail(conn: Connection, set_context: SetContext, doc_id: int, message: str) -> str:
    with conn.transaction():
        set_context(conn)
        conn.execute("SELECT fail_document_analysis(%s, %s)", (doc_id, message[:2000]))
    return "Failed"


def reclaim_stale(conn: Connection, set_context: SetContext, minutes: int) -> list[int]:
    """Processing for longer than `minutes` -> Pending (needs an admin context). Returns the doc_ids."""
    with conn.transaction():
        set_context(conn)
        rows = conn.execute("SELECT reclaim_stale_analyses(%s) AS doc_id", (minutes,)).fetchall()
    ids = sorted(r["doc_id"] if isinstance(r, dict) else r[0] for r in rows)
    if ids:
        log.warning("reclaimed %s stale analysis run(s) (Processing > %s min): %s", len(ids), minutes, ids)
    return ids


def pending_ids(conn: Connection, set_context: SetContext, limit: int | None = None) -> list[int]:
    with conn.transaction():
        set_context(conn)
        rows = conn.execute("SELECT doc_id FROM document WHERE analysis_status = 'Pending' ORDER BY doc_id LIMIT %s",
                            (limit,)).fetchall()
    return [r["doc_id"] if isinstance(r, dict) else r[0] for r in rows]


def run_pending(conn: Connection, set_context: SetContext, limit: int | None = None,
                progress: Callable[[int, str], None] | None = None) -> dict[str, int]:
    """Every Pending document (that the context may write), in doc_id order."""
    counts = {"Done": 0, "Failed": 0, "skipped": 0}
    for doc_id in pending_ids(conn, set_context, limit):
        status = run_document(conn, set_context, doc_id)
        counts[status] += 1
        if progress:
            progress(doc_id, status)
    return counts
