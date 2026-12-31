from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..db import fetch_all, fetch_one, paged, scalar
from ..deps import ANY_ROLE, Pagination, get_db, require_roles
from ..schemas.common import ERROR_RESPONSES
from ..schemas.enums import CaseStatus, CaseType, Priority
from ..schemas.requests import AssignmentCreate, CaseCreate, CaseUpdate
from ..security import TokenUser
from .common import like_pattern, require_visible_case

router = APIRouter(prefix="/cases", tags=["cases"], responses=ERROR_RESPONSES)

_CASE_COLS = ("case_id, court_case_no, title, case_type, status, priority, filing_date, closing_date, duration_days, "
              "client_id, client_name, court_id, court_name, court_type, lead_lawyer_id, lead_lawyer_name")


@router.get("", summary="List cases visible to the caller (RLS), with filters")
def list_cases(pg: Pagination = Depends(), status_: CaseStatus | None = Query(None, alias="status"),
               case_type: CaseType | None = None, priority: Priority | None = None,
               q: str | None = Query(None, max_length=100, description="matches title or court case number"),
               _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    where, params = ["true"], {}
    if status_:
        where.append("status = %(st)s::case_status")
        params["st"] = status_.value
    if case_type:
        where.append("case_type = %(ct)s::case_type")
        params["ct"] = case_type.value
    if priority:
        where.append("priority = %(pr)s::priority")
        params["pr"] = priority.value
    if q:
        where.append("(title ILIKE %(q)s OR court_case_no ILIKE %(q)s)")
        params["q"] = like_pattern(q)
    return paged(db, f"SELECT {_CASE_COLS} FROM v_case WHERE {' AND '.join(where)} "
                     f"ORDER BY filing_date DESC, case_id DESC", params, pg.page, pg.size)


@router.get("/{case_id}", summary="Case detail: client, court, lawyers, parties, hearings, documents, notes, invoices")
def get_case(case_id: int, user: TokenUser = Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    case = fetch_one(db, f"SELECT {_CASE_COLS} FROM v_case WHERE case_id = %s", (case_id,))
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Case {case_id} not found")
    p = (case_id,)
    case["client"] = fetch_one(db, """
        SELECT c.client_id, concat_ws(' ', c.fname, c.lname) AS name, c.client_type, c.email, c.city,
               coalesce((SELECT array_agg(phone ORDER BY phone) FROM client_phone ph WHERE ph.client_id = c.client_id), '{}') AS phones
        FROM client c WHERE c.client_id = %s""", (case["client_id"],))
    case["court"] = fetch_one(db, "SELECT court_id, court_name, court_type, city, state FROM court WHERE court_id = %s",
                              (case["court_id"],))
    case["lawyers"] = fetch_all(db, """
        SELECT a.lawyer_id, l.fname || ' ' || l.lname AS name, a.role, a.assigned_date
        FROM case_assignment a JOIN lawyer l USING (lawyer_id) WHERE a.case_id = %s ORDER BY a.role DESC, l.lname""", p)
    case["parties"] = fetch_all(db, """
        SELECT cp.party_id, pa.name, pa.party_type, cp.party_role, cp.engagement_date
        FROM case_party cp JOIN party pa USING (party_id) WHERE cp.case_id = %s ORDER BY cp.party_role, pa.name""", p)
    case["hearings"] = fetch_all(db, """
        SELECT h.hearing_no, h.hearing_date, h.purpose, h.outcome, h.next_date, h.judge_id, j.name AS judge_name
        FROM hearing h JOIN judge j USING (judge_id) WHERE h.case_id = %s ORDER BY h.hearing_no""", p)
    case["documents"] = fetch_all(db, """
        SELECT doc_id, title, doc_type, file_format, upload_date, hearing_no, analysis_status, file_name, file_size_bytes
        FROM document WHERE case_id = %s ORDER BY upload_date, doc_id""", p)
    # case_note is internal work product: clients have no privilege on it at all (DB grant + RLS)
    case["notes"] = None if user.role == "client" else fetch_all(db, """
        SELECT n.note_id, n.note_type, n.content, n.created_on, n.lawyer_id, l.fname || ' ' || l.lname AS lawyer_name
        FROM case_note n JOIN lawyer l USING (lawyer_id) WHERE n.case_id = %s ORDER BY n.created_on, n.note_id""", p)
    case["invoices"] = fetch_all(db, """
        SELECT i.invoice_id, i.period_start, i.period_end, i.issue_date, i.due_date, i.total_amount, i.status,
               coalesce((SELECT sum(amount) FROM payment pm WHERE pm.invoice_id = i.invoice_id), 0) AS amount_paid
        FROM invoice i WHERE i.case_id = %s ORDER BY i.issue_date""", p)
    return case


@router.post("", status_code=201, summary="Open a case (admin) - calls create_case()")
def create_case(body: CaseCreate, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    new_id = scalar(db, "SELECT create_case(%s, %s, %s, %s, %s::case_type, %s::priority, %s::date)",
                    (body.client_id, body.court_id, body.court_case_no, body.title, body.case_type.value,
                     body.priority.value, body.filing_date))
    return fetch_one(db, f"SELECT {_CASE_COLS} FROM v_case WHERE case_id = %s", (new_id,))


@router.get("/{case_id}/lawyer-candidates",
            summary="Unassigned lawyers specialised in the case's type, with workload and win record (admin)")
def lawyer_candidates(case_id: int, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    require_visible_case(db, case_id)
    return fetch_all(db, """
        SELECT v.lawyer_id, v.full_name, v.specializations, v.experience_yrs,
               w.active_cases, w.active_high_priority, r.decided_cases, r.won_cases, r.win_rate_pct
        FROM legal_case c
        JOIN lawyer_specialization s  ON s.specialization::text = c.case_type::text
        JOIN v_lawyer v               ON v.lawyer_id = s.lawyer_id
        JOIN v_caseload_per_lawyer w  ON w.lawyer_id = s.lawyer_id
        JOIN v_lawyer_win_record r    ON r.lawyer_id = s.lawyer_id
        WHERE c.case_id = %s
          AND NOT EXISTS (SELECT 1 FROM case_assignment a WHERE a.case_id = c.case_id AND a.lawyer_id = s.lawyer_id)
        ORDER BY w.active_cases, r.win_rate_pct DESC NULLS LAST, v.experience_yrs DESC, v.lawyer_id""", (case_id,))


@router.post("/{case_id}/assignments", status_code=201,
             summary="Assign a lawyer as Lead/Associate (admin) - calls assign_lawyer_to_case()")
def assign_lawyer(case_id: int, body: AssignmentCreate, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    require_visible_case(db, case_id)
    msg = scalar(db, "SELECT assign_lawyer_to_case(%s, %s, %s::assignment_role, %s::date)",
                 (case_id, body.lawyer_id, body.role.value, body.assigned_date))
    return {"case_id": case_id, "lawyer_id": body.lawyer_id, "role": body.role.value,
            "message": msg, "warning": msg.startswith("WARNING")}


@router.patch("/{case_id}", summary="Update status / priority (admin or assigned lawyer)")
def update_case(case_id: int, body: CaseUpdate, _u=Depends(require_roles("admin", "lawyer")), db=Depends(get_db)):
    data = body.model_dump(exclude_unset=True, mode="json")
    sets, params = [], {"id": case_id}
    for col, cast in (("status", "case_status"), ("priority", "priority"), ("closing_date", "date")):
        if col in data:
            sets.append(f"{col} = %({col})s::{cast}")
            params[col] = data[col]
    if data.get("status") and data["status"] != "Closed":
        sets.append("closing_date = NULL")
    row = fetch_one(db, f"UPDATE legal_case SET {', '.join(sets)} WHERE case_id = %(id)s RETURNING case_id", params)
    if row is None:                                   # not found, or RLS hid / protected it
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Case {case_id} not found")
    return fetch_one(db, f"SELECT {_CASE_COLS} FROM v_case WHERE case_id = %s", (case_id,))
