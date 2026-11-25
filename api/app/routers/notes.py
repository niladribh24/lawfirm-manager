from fastapi import APIRouter, Depends

from ..db import fetch_all, fetch_one, scalar
from ..deps import get_db, require_roles
from ..schemas.common import ERROR_RESPONSES
from ..schemas.requests import NoteCreate
from .common import require_visible_case

router = APIRouter(prefix="/cases/{case_id}/notes", tags=["notes"], responses=ERROR_RESPONSES)

_N = """SELECT n.note_id, n.case_id, n.note_type, n.content, n.created_on, n.lawyer_id,
               l.fname || ' ' || l.lname AS lawyer_name FROM case_note n JOIN lawyer l USING (lawyer_id)"""


@router.get("", summary="Internal notes of a case (admin, assigned lawyers - never clients)")
def list_notes(case_id: int, _u=Depends(require_roles("admin", "lawyer")), db=Depends(get_db)):
    require_visible_case(db, case_id)
    return fetch_all(db, f"{_N} WHERE n.case_id = %s ORDER BY n.created_on, n.note_id", (case_id,))


@router.post("", status_code=201, summary="Add a note as the logged-in lawyer - calls add_case_note()")
def add_note(case_id: int, body: NoteCreate, _u=Depends(require_roles("lawyer")), db=Depends(get_db)):
    require_visible_case(db, case_id)
    note_id = scalar(db, "SELECT add_case_note(%s, %s::note_type, %s)", (case_id, body.note_type.value, body.content))
    return fetch_one(db, f"{_N} WHERE n.note_id = %s", (note_id,))
