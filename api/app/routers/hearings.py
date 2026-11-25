from fastapi import APIRouter, Depends

from ..db import fetch_all, fetch_one, scalar
from ..deps import ANY_ROLE, get_db, require_roles
from ..schemas.common import ERROR_RESPONSES
from ..schemas.requests import HearingCreate, HearingOutcomeIn
from .common import require_visible_case

router = APIRouter(tags=["hearings"], responses=ERROR_RESPONSES)

_H = """SELECT h.case_id, h.hearing_no, h.hearing_date, h.purpose, h.outcome, h.next_date, h.judge_id,
               j.name AS judge_name FROM hearing h JOIN judge j USING (judge_id)"""


@router.get("/hearings/upcoming", summary="Hearings in the next 7 days (v_upcoming_hearings, RLS-filtered)")
def upcoming(_u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    return {"today": scalar(db, "SELECT app_today()"),
            "items": fetch_all(db, "SELECT * FROM v_upcoming_hearings ORDER BY hearing_date, case_id")}


@router.get("/cases/{case_id}/hearings", summary="Hearings of a case")
def list_hearings(case_id: int, _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    require_visible_case(db, case_id)
    return fetch_all(db, f"{_H} WHERE h.case_id = %s ORDER BY h.hearing_no", (case_id,))


@router.post("/cases/{case_id}/hearings", status_code=201,
             summary="Schedule the next hearing (admin, assigned lawyer) - calls schedule_hearing()")
def schedule(case_id: int, body: HearingCreate, _u=Depends(require_roles("admin", "lawyer")), db=Depends(get_db)):
    require_visible_case(db, case_id)
    no = scalar(db, "SELECT schedule_hearing(%s, %s::date, %s::hearing_purpose, %s)",
                (case_id, body.hearing_date, body.purpose.value, body.judge_id))
    return fetch_one(db, f"{_H} WHERE h.case_id = %s AND h.hearing_no = %s", (case_id, no))


@router.post("/cases/{case_id}/hearings/{hearing_no}/outcome",
             summary="Record a hearing's outcome (lawyer) - calls record_hearing_outcome()")
def record_outcome(case_id: int, hearing_no: int, body: HearingOutcomeIn,
                   _u=Depends(require_roles("lawyer")), db=Depends(get_db)):
    require_visible_case(db, case_id)
    new_status = scalar(db, "SELECT record_hearing_outcome(%s, %s, %s::hearing_outcome)",
                        (case_id, hearing_no, body.outcome.value))
    return {"case_id": case_id, "hearing_no": hearing_no, "outcome": body.outcome.value, "case_status": new_status}
