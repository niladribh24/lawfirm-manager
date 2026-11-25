"""Admin-only account management. Lawyers and admins are never self-registered."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..db import fetch_one, paged, scalar
from ..deps import Pagination, get_db, require_roles
from ..schemas.accounts import ActiveIn, AdminCreateIn, LawyerCreateIn, PasswordResetIn
from ..schemas.common import ERROR_RESPONSES
from ..security import hash_password
from .common import like_pattern

router = APIRouter(prefix="/users", tags=["users"], responses=ERROR_RESPONSES)

_USERS = """
    SELECT u.user_id, u.username, u.role, u.is_active, u.lawyer_id, u.client_id, u.created_at, u.updated_at,
           coalesce(l.fname || ' ' || l.lname, concat_ws(' ', c.fname, c.lname), 'Administrator') AS display_name,
           coalesce(l.email, c.email) AS email
    FROM app_user u
    LEFT JOIN lawyer l ON l.lawyer_id = u.lawyer_id
    LEFT JOIN client c ON c.client_id = u.client_id
"""


@router.get("", summary="List login accounts (admin). Password hashes are never selected.")
def list_users(pg: Pagination = Depends(), role: Literal["admin", "lawyer", "client"] | None = None,
               active: bool | None = None, q: str | None = Query(None, max_length=100),
               _u=Depends(require_roles("admin")), db=Depends(get_db)):
    where, params = ["true"], {}
    if role:
        where.append("u.role = %(role)s::user_role")
        params["role"] = role
    if active is not None:
        where.append("u.is_active = %(active)s")
        params["active"] = active
    if q:
        where.append("(u.username ILIKE %(q)s OR l.fname || ' ' || l.lname ILIKE %(q)s "
                     "OR concat_ws(' ', c.fname, c.lname) ILIKE %(q)s)")
        params["q"] = like_pattern(q)
    return paged(db, f"{_USERS} WHERE {' AND '.join(where)} ORDER BY u.user_id", params, pg.page, pg.size)


def _get(db, user_id: int) -> dict:
    row = fetch_one(db, f"{_USERS} WHERE u.user_id = %s", (user_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {user_id} not found")
    return row


@router.post("/lawyers", status_code=201, summary="Create a lawyer + specializations + login (admin_create_lawyer())")
def create_lawyer(body: LawyerCreateIn, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    row = fetch_one(db, """SELECT * FROM admin_create_lawyer(%s, %s, %s, %s, %s, %s, %s, %s::date, %s, %s,
                                                             %s::specialization[])""",
                    (body.username, hash_password(body.password), body.bar_id, body.fname, body.lname, body.email,
                     body.phone, body.enrollment_date, body.hourly_rate, body.supervisor_id,
                     [s.value for s in body.specializations]))
    return _get(db, row["user_id"])


@router.post("/admins", status_code=201, summary="Create another admin login (admin_create_admin())")
def create_admin(body: AdminCreateIn, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    user_id = scalar(db, "SELECT admin_create_admin(%s, %s)", (body.username, hash_password(body.password)))
    return _get(db, user_id)


@router.post("/{user_id}/password", summary="Reset a user's password (admin_reset_password())")
def reset_password(user_id: int, body: PasswordResetIn, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    _get(db, user_id)
    db.execute("SELECT admin_reset_password(%s, %s)", (user_id, hash_password(body.password)))
    return {"user_id": user_id, "message": "Password updated"}


@router.patch("/{user_id}/active", summary="Enable / disable a login (admin_set_user_active())")
def set_active(user_id: int, body: ActiveIn, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    _get(db, user_id)
    db.execute("SELECT admin_set_user_active(%s, %s)", (user_id, body.is_active))
    return _get(db, user_id)
