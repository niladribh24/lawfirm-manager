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


@router.get("/{lawyer_id}", summary="One lawyer (+ caseload for staff)")
def get_lawyer(lawyer_id: int, user: TokenUser = Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    row = fetch_one(db, f"SELECT {_COLS} FROM v_lawyer WHERE lawyer_id = %s", (lawyer_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Lawyer {lawyer_id} not found")
    if user.role in ("admin", "lawyer"):      # v_caseload_per_lawyer reads time_entry: no client privilege
        row["caseload"] = fetch_one(db, "SELECT total_cases, active_cases, active_as_lead, active_high_priority, "
                                        "hours_logged FROM v_caseload_per_lawyer WHERE lawyer_id = %s", (lawyer_id,))
    return row
