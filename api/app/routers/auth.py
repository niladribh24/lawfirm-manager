from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from ..config import get_settings
from ..db import fetch_one
from ..deps import ANY_ROLE, get_anon_db, get_db, require_roles
from ..schemas.accounts import RegisterIn
from ..schemas.common import ERROR_RESPONSES
from ..security import (TokenUser, create_access_token, hash_password, lockout, register_limiter,
                        verify_password)

router = APIRouter(prefix="/auth", tags=["auth"])

INVALID = "Invalid credentials"          # one message for unknown user AND wrong password


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: str
    user_id: int
    lawyer_id: int | None
    client_id: int | None


def _token_out(user: TokenUser) -> TokenOut:
    return TokenOut(access_token=create_access_token(user), expires_in=get_settings().jwt_expire_minutes * 60,
                    role=user.role, user_id=user.user_id, lawyer_id=user.lawyer_id, client_id=user.client_id)


@router.post("/login", response_model=TokenOut, summary="OAuth2 password login -> JWT (60 min)")
def login(form: OAuth2PasswordRequestForm = Depends(), db=Depends(get_anon_db)):
    username = form.username.strip().lower()
    remaining = lockout.locked_for(username)
    if remaining:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many failed login attempts. Try again later.",
                            headers={"Retry-After": str(remaining)})
    row = None
    if 0 < len(username) <= 60 and 0 < len(form.password) <= 128:
        row = fetch_one(db, "SELECT * FROM api_auth_lookup(%s)", (username,))
    if not verify_password(form.password, row["password_hash"] if row else None):
        lockout.record_failure(username)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID, headers={"WWW-Authenticate": "Bearer"})
    if not row["is_active"]:
        # only revealed after a correct password, so it does not help account enumeration
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is disabled. Contact an administrator.")
    lockout.record_success(username)
    return _token_out(TokenUser(user_id=row["user_id"], username=row["username"], role=row["role"],
                                lawyer_id=row["lawyer_id"], client_id=row["client_id"]))


@router.post("/register", response_model=TokenOut, status_code=201, responses=ERROR_RESPONSES,
             summary="Public client sign-up (always role 'client') -> logged in. 5 per IP per 10 min.")
def register(body: RegisterIn, request: Request, db=Depends(get_anon_db)):
    ip = request.client.host if request.client else "unknown"
    wait = register_limiter.hit(ip)
    if wait:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many sign-ups from this address. Try again later.",
                            headers={"Retry-After": str(wait)})
    # bcrypt in Python; the database only ever receives the hash
    row = fetch_one(db, "SELECT * FROM register_client(%s, %s, %s::client_type, %s, %s, %s, %s, %s, %s, %s)",
                    (body.username, hash_password(body.password), body.client_type.value, body.fname, body.lname,
                     body.email, body.phone, body.street, body.city, body.pincode))
    return _token_out(TokenUser(user_id=row["user_id"], username=body.username, role="client",
                                lawyer_id=None, client_id=row["client_id"]))


@router.get("/me", summary="Who am I (token claims + profile)")
def me(user: TokenUser = Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    profile = None
    if user.role == "lawyer":
        profile = fetch_one(db, "SELECT lawyer_id, full_name, email, bar_id, experience_yrs, specializations "
                                "FROM v_lawyer WHERE lawyer_id = %s", (user.lawyer_id,))
    elif user.role == "client":
        profile = fetch_one(db, "SELECT client_id, concat_ws(' ', fname, lname) AS name, email, client_type, city "
                                "FROM client WHERE client_id = %s", (user.client_id,))
    return {"user_id": user.user_id, "username": user.username, "role": user.role,
            "lawyer_id": user.lawyer_id, "client_id": user.client_id, "profile": profile}
