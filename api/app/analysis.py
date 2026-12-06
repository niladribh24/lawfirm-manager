"""Runs the NLP extractor (nlp/) for a document after an upload.

Ordering matters: FastAPI runs a request's background tasks BEFORE it finishes the request's
yield dependencies, i.e. before get_db() COMMITs the upload. A background task that analysed the
document itself would therefore wait on a row that is not committed yet - and hold the upload
transaction open while it waited. So the background task only hands the job to a small worker
pool and returns; the request then commits, and the worker (retrying briefly) finds the document.

The worker runs with the uploader's own context: a lawyer can only analyse documents of their own
cases (save_nlp_analysis re-checks that in the database).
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
_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="nlp")


def analyse_in_background(user: TokenUser, doc_id: int) -> None:
    """FastAPI background task: queue the analysis and return at once (see the module docstring)."""
    if get_settings().nlp_on_upload:
        _workers.submit(_analyse, user, doc_id)


def _analyse(user: TokenUser, doc_id: int, attempts: int = 6) -> None:
    from nlp.jobs import run_document          # imported here: spaCy loads on first use, not at API start

    for i in range(attempts):
        try:
            with get_pool().connection() as conn:
                status = run_document(conn, lambda c: set_context(c, user), doc_id)
            log.info("document %s analysis: %s", doc_id, status)   # skipped = another worker has it
            return
        except Exception as exc:               # "Document N not found" until the upload has committed
            log.warning("analysis of document %s, attempt %s: %s", doc_id, i + 1, exc.__class__.__name__)
        time.sleep(0.25 * (i + 1))
    log.error("document %s was not analysed after %s attempts; it stays Pending for `make nlp-run`",
              doc_id, attempts)
