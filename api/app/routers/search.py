import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from nlp.embeddings import embed
from ..db import fetch_all
from ..deps import ANY_ROLE, get_db, require_roles
from .common import like_pattern

router = APIRouter(tags=["search"])
log = logging.getLogger(__name__)

_HEADLINE = "StartSel=<mark>, StopSel=</mark>, MaxWords=35, MinWords=12, MaxFragments=2, FragmentDelimiter=' … '"


@router.get("/search", summary="Keyword or semantic document search, plus case title lookup")
def search(q: str = Query(..., min_length=2, max_length=200, description="websearch syntax: words, \"phrases\", -exclude, or"),
           limit: int = Query(10, ge=1, le=50),
           mode: Literal["keyword", "semantic"] = "keyword",
           _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    if mode == "semantic":
        if not q.strip():
            raise HTTPException(status_code=422, detail="Enter a search query")
        docs = semantic_documents(db, q, limit)
    else:
        docs = keyword_documents(db, q, limit)
    cases = fetch_all(db, """
        SELECT case_id, court_case_no, title, case_type, status FROM legal_case
        WHERE title ILIKE %(p)s OR court_case_no ILIKE %(p)s
        ORDER BY filing_date DESC LIMIT %(limit)s""", {"p": like_pattern(q), "limit": limit})
    return {"query": q, "documents": docs, "cases": cases}


def keyword_documents(db, q: str, limit: int):
    return fetch_all(db, """
        WITH query AS (SELECT websearch_to_tsquery('english', %(q)s) AS tsq)
        SELECT d.doc_id, d.case_id, c.court_case_no, d.title, d.doc_type, d.file_format, d.upload_date,
               round(ts_rank(d.search_vector, query.tsq)::numeric, 4) AS rank,
               ts_headline('english', d.content_text, query.tsq, %(opts)s) AS snippet
        FROM document d JOIN legal_case c ON c.case_id = d.case_id, query
        WHERE d.search_vector @@ query.tsq
        ORDER BY rank DESC, d.doc_id
        LIMIT %(limit)s""", {"q": q, "opts": _HEADLINE, "limit": limit})


def semantic_documents(db, q: str, limit: int):
    try:
        vector = embed(q)
    except Exception:
        log.exception("semantic search model unavailable")
        raise HTTPException(status_code=503, detail="Semantic search model unavailable") from None
    return fetch_all(db, """
        SELECT d.doc_id, d.case_id, c.court_case_no, d.title, d.doc_type, d.file_format, d.upload_date,
               1 - (d.embedding <=> %(vector)s::real[]::vector) AS rank,
               left(d.content_text, 280) AS snippet
        FROM document d JOIN legal_case c ON c.case_id = d.case_id
        WHERE d.embedding IS NOT NULL
        ORDER BY rank DESC, d.doc_id
        LIMIT %(limit)s""", {"vector": vector, "limit": limit})
