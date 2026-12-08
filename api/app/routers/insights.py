"""Document insights (NLP results) for a case or one document, re-analysis, and the deadline report.

Reads go through v_case_document_insights / v_upcoming_deadlines (db/07_nlp_search.sql). Both are
security_invoker views, so Row-Level Security decides what the caller sees; there is no role or
ownership filtering in Python. A document or case the caller cannot see is a 404, like elsewhere.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from ..analysis import analyse_in_background
from ..db import fetch_all, fetch_one, paged, scalar
from ..deps import ANY_ROLE, Pagination, get_db, require_roles
from ..schemas.common import ERROR_RESPONSES
from ..schemas.insights import CaseInsights, DeadlinePage, DocumentInsight, ReanalyzeOut
from ..security import TokenUser
from .common import require_visible_case

router = APIRouter(tags=["insights"], responses=ERROR_RESPONSES)

_INSIGHT_COLS = ("doc_id, case_id, title, doc_type, upload_date, analysis_status, analysis_error, analysis_no, "
                 "model_version, analyzed_on, summary, predicted_type, confidence, urgency_flag, type_mismatch, "
                 "parties, dates, sections, citations, clauses, deadlines, type_scores")


@router.get("/cases/{case_id}/insights", response_model=CaseInsights,
            summary="NLP insights for every document of a case (latest analysis each), plus case-level roll-ups")
def case_insights(case_id: int, _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    case = require_visible_case(db, case_id)
    docs = fetch_all(db, f"SELECT {_INSIGHT_COLS} FROM v_case_document_insights WHERE case_id = %s "
                         "ORDER BY upload_date, doc_id", (case_id,))
    by_status: dict[str, int] = {}
    types: dict[str, int] = {}
    parties: dict[str, dict] = {}
    deadlines = []
    for d in docs:
        by_status[d["analysis_status"]] = by_status.get(d["analysis_status"], 0) + 1
        if d["predicted_type"]:
            types[d["predicted_type"]] = types.get(d["predicted_type"], 0) + 1
        for p in d["parties"]:
            known = parties.setdefault(p["name"].casefold(), dict(p))
            if not known.get("role_label") and p.get("role_label"):      # a later document names the role
                known.update(role=p.get("role"), role_label=p.get("role_label"))
        deadlines += [{**dl, "doc_id": d["doc_id"], "doc_title": d["title"]} for dl in d["deadlines"]]
    return {"case_id": case_id, "case_type": case["case_type"], "documents_total": len(docs),
            "by_status": by_status, "predicted_types": types, "parties": list(parties.values()),
            "deadlines": sorted(deadlines, key=lambda x: (x["date"], x["doc_id"])), "documents": docs}


@router.get("/documents/{doc_id}/analysis", response_model=DocumentInsight,
            summary="The latest NLP analysis of a document (analysis_no is null until one exists)")
def document_analysis(doc_id: int, _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    row = fetch_one(db, f"SELECT {_INSIGHT_COLS} FROM v_case_document_insights WHERE doc_id = %s", (doc_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {doc_id} not found")
    return row


@router.post("/documents/{doc_id}/reanalyze", response_model=ReanalyzeOut, status_code=202,
             summary="Queue a fresh analysis (admin, the case's lawyers). Runs in the background as the caller; "
                     "the result is a new analysis_no, earlier ones are kept")
def reanalyze(doc_id: int, background: BackgroundTasks,
              user: TokenUser = Depends(require_roles("admin", "lawyer")),
              db=Depends(get_db, scope="function")):     # COMMIT before the 202 and the job (B3)
    if scalar(db, "SELECT 1 FROM document WHERE doc_id = %s", (doc_id,)) is None:     # RLS: hidden == missing
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Document {doc_id} not found")
    # Done | Failed -> Pending; the database refuses (P0001 -> 422) for a run in progress unless admin,
    # and re-checks that this user may write the case
    new_status = scalar(db, "SELECT request_reanalysis(%s)::text", (doc_id,))
    background.add_task(analyse_in_background, user, doc_id)       # as THIS user, after the commit
    return {"doc_id": doc_id, "analysis_status": new_status,
            "message": "Re-analysis queued; the status moves Pending -> Processing -> Done."}


@router.get("/reports/deadlines", response_model=DeadlinePage,
            summary="Deadlines from today on, found in analysed documents (RLS: admin all, lawyer assigned cases, "
                    "client own cases). Closed cases are left out")
def deadlines(status_: Literal["urgent", "upcoming", "later"] | None = Query(None, alias="status"),
              case_id: int | None = Query(None, gt=0),
              pg: Pagination = Depends(), _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    where, params = ["true"], {}
    if status_:
        where.append("status = %(st)s")
        params["st"] = status_
    if case_id:
        where.append("case_id = %(c)s")
        params["c"] = case_id
    return paged(db, f"SELECT * FROM v_upcoming_deadlines WHERE {' AND '.join(where)} "
                     "ORDER BY deadline_date, case_id, doc_id", params, pg.page, pg.size)
