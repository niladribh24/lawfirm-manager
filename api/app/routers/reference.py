from fastapi import APIRouter, Depends

from ..db import fetch_all
from ..deps import ANY_ROLE, get_db, require_roles

router = APIRouter(tags=["reference"])


@router.get("/courts", summary="Courts with their judges (reference data for forms)")
def courts(_u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    return fetch_all(db, """
        SELECT c.court_id, c.court_name, c.court_type, c.city, c.state,
               coalesce((SELECT json_agg(json_build_object('judge_id', j.judge_id, 'name', j.name,
                                                           'designation', j.designation) ORDER BY j.judge_id)
                         FROM judge j WHERE j.court_id = c.court_id), '[]') AS judges
        FROM court c ORDER BY c.court_id""")
