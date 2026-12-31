from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..db import fetch_one, paged
from ..deps import ANY_ROLE, Pagination, get_db, require_roles
from ..schemas.common import ERROR_RESPONSES
from ..schemas.enums import Specialization
from ..security import TokenUser
from .common import like_pattern

router = APIRouter(prefix="/lawyers", tags=["lawyers"], responses=ERROR_RESPONSES)

_COLS = ("lawyer_id, bar_id, full_name, email, phone, enrollment_date, experience_yrs, hourly_rate, "
         "supervisor_id, supervisor_name, specializations")

_ASSIGNED_CASES = """
    FROM case_assignment a
    JOIN legal_case c ON c.case_id = a.case_id
    LEFT JOIN LATERAL (
        SELECT h.outcome
        FROM hearing h
        WHERE c.status = 'Closed' AND h.case_id = c.case_id AND is_final_outcome(h.outcome)
        ORDER BY h.hearing_no DESC
        LIMIT 1
    ) final_hearing ON true
"""

_DIRECTORY_SELECT = f"""
    SELECT v.lawyer_id, v.full_name, v.bar_id, v.specializations, u.is_active,
           stats.total_cases, stats.current_cases, stats.successes
    FROM v_lawyer v
    LEFT JOIN app_user u ON u.lawyer_id = v.lawyer_id
    CROSS JOIN LATERAL (
        SELECT count(*) AS total_cases,
               count(*) FILTER (WHERE c.status <> 'Closed') AS current_cases,
               count(*) FILTER (WHERE final_hearing.outcome IN ('Decreed', 'Acquitted')) AS successes
        {_ASSIGNED_CASES}
        WHERE a.lawyer_id = v.lawyer_id
    ) stats
"""


@router.get("", summary="Lawyers with specializations and experience_yrs (from v_lawyer)")
def list_lawyers(pg: Pagination = Depends(), specialization: Specialization | None = None,
                 q: str | None = Query(None, max_length=100),
                 _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    where, params = ["true"], {}
    if specialization:
        where.append("EXISTS (SELECT 1 FROM lawyer_specialization s WHERE s.lawyer_id = v.lawyer_id "
                     "AND s.specialization = %(sp)s::specialization)")
        params["sp"] = specialization.value
    if q:
        where.append("(v.full_name ILIKE %(q)s OR v.bar_id ILIKE %(q)s)")
        params["q"] = like_pattern(q)
    return paged(db, f"SELECT {_COLS} FROM v_lawyer v WHERE {' AND '.join(where)} ORDER BY v.lawyer_id",
                 params, pg.page, pg.size)


@router.get("/directory", summary="Lawyer accounts and assigned-case counts (admin)")
def lawyer_directory(pg: Pagination = Depends(), q: str | None = Query(None, max_length=100),
                     _u=Depends(require_roles("admin")), db=Depends(get_db)):
    where = "WHERE v.full_name ILIKE %(q)s OR v.bar_id ILIKE %(q)s" if q else ""
    params = {"q": like_pattern(q)} if q else {}
    return paged(db, f"{_DIRECTORY_SELECT} {where} ORDER BY v.full_name, v.lawyer_id",
                 params, pg.page, pg.size)


@router.get("/{lawyer_id}/cases", summary="One lawyer's assigned cases and recorded outcomes (admin)")
def lawyer_cases(lawyer_id: int, pg: Pagination = Depends(), current_only: bool = False,
                 _u=Depends(require_roles("admin")), db=Depends(get_db)):
    lawyer = fetch_one(db, f"{_DIRECTORY_SELECT} WHERE v.lawyer_id = %s", (lawyer_id,))
    if lawyer is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Lawyer {lawyer_id} not found")

    current = "AND c.status <> 'Closed'" if current_only else ""
    cases = paged(db, f"""
        SELECT c.case_id, c.court_case_no, c.title, c.status, c.case_type,
               a.role AS assignment_role, final_hearing.outcome AS final_outcome
        {_ASSIGNED_CASES}
        WHERE a.lawyer_id = %(lawyer_id)s {current}
        ORDER BY c.filing_date DESC, c.case_id DESC
    """, {"lawyer_id": lawyer_id}, pg.page, pg.size)
    return {"lawyer": lawyer, "cases": cases}


@router.get("/{lawyer_id}", summary="One lawyer (+ caseload for staff)")
def get_lawyer(lawyer_id: int, user: TokenUser = Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    row = fetch_one(db, f"SELECT {_COLS} FROM v_lawyer WHERE lawyer_id = %s", (lawyer_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Lawyer {lawyer_id} not found")
    if user.role in ("admin", "lawyer"):      # v_caseload_per_lawyer reads time_entry: no client privilege
        row["caseload"] = fetch_one(db, "SELECT total_cases, active_cases, active_as_lead, active_high_priority, "
                                        "hours_logged FROM v_caseload_per_lawyer WHERE lawyer_id = %s", (lawyer_id,))
    return row
