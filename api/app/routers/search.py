from fastapi import APIRouter, Depends, Query

from ..db import fetch_all
from ..deps import ANY_ROLE, get_db, require_roles
from .common import like_pattern

router = APIRouter(tags=["search"])

_HEADLINE = "StartSel=<mark>, StopSel=</mark>, MaxWords=35, MinWords=12, MaxFragments=2, FragmentDelimiter=' … '"


@router.get("/search", summary="Keyword search: documents (full text, ranked, highlighted) + case titles")
def search(q: str = Query(..., min_length=2, max_length=200, description="websearch syntax: words, \"phrases\", -exclude, or"),
           limit: int = Query(10, ge=1, le=50),
           _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    docs = fetch_all(db, """
        WITH query AS (SELECT websearch_to_tsquery('english', %(q)s) AS tsq)
        SELECT d.doc_id, d.case_id, c.court_case_no, d.title, d.doc_type, d.file_format, d.upload_date,
               round(ts_rank(d.search_vector, query.tsq)::numeric, 4) AS rank,
               ts_headline('english', d.content_text, query.tsq, %(opts)s) AS snippet
        FROM document d JOIN legal_case c ON c.case_id = d.case_id, query
        WHERE d.search_vector @@ query.tsq
        ORDER BY rank DESC, d.doc_id
        LIMIT %(limit)s""", {"q": q, "opts": _HEADLINE, "limit": limit})
    cases = fetch_all(db, """
        SELECT case_id, court_case_no, title, case_type, status FROM legal_case
        WHERE title ILIKE %(p)s OR court_case_no ILIKE %(p)s
        ORDER BY filing_date DESC LIMIT %(limit)s""", {"p": like_pattern(q), "limit": limit})
    return {"query": q, "documents": docs, "cases": cases}
