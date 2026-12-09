"""FastAPI dependencies: current user from the JWT, role guards, and the per-request DB transaction."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

from fastapi import Depends, HTTPException, Query, status
from fastapi.security import OAuth2PasswordBearer
from psycopg import Connection, errors as pgerr

from .db import get_pool
from .security import TokenUser, decode_access_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

_UNAUTH = {"WWW-Authenticate": "Bearer"}


def get_current_user(token: str | None = Depends(oauth2_scheme)) -> TokenUser:
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers=_UNAUTH)
    try:
        return decode_access_token(token)
    except ValueError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token", headers=_UNAUTH) from None


def require_roles(*roles: str) -> Callable[..., TokenUser]:
    """Route guard: 401 without a valid token, 403 if the token's role is not allowed."""
    allowed = set(roles)

    def _guard(user: TokenUser = Depends(get_current_user)) -> TokenUser:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"Role '{user.role}' may not access this endpoint (allowed: {', '.join(sorted(allowed))})")
        return user
    return _guard


ANY_ROLE = ("admin", "lawyer", "client")


def set_context(conn: Connection, user: TokenUser) -> None:
    """MUST be the first statement of the transaction: app_api has no table access before it."""
    try:
        conn.execute("SELECT set_app_context(%s, %s, %s, %s)",
                     (user.role, user.user_id, user.lawyer_id, user.client_id))
    except pgerr.RaiseException:
        # token is well-formed but no longer matches an app_user row
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token", headers=_UNAUTH) from None


def get_db(user: TokenUser = Depends(get_current_user)) -> Iterator[Connection]:
    """One transaction per request: BEGIN; SELECT set_app_context(...); <route queries>; COMMIT.

    Any exception inside the route rolls the whole transaction back. Because set_app_context()
    uses transaction-local settings (SET LOCAL ROLE, set_config(..., true)), nothing leaks to
    the next request that reuses the pooled connection.
    """
    with get_pool().connection() as conn:
        with conn.transaction():
            set_context(conn, user)
            yield conn


@contextmanager
def user_session(user: TokenUser) -> Iterator[Connection]:
    """A short transaction with the user's context, for routes that must not hold a connection for the
    whole request (POST /chat reads under Row-Level Security, then calls a slow external service)."""
    with get_pool().connection() as conn:
        with conn.transaction():
            set_context(conn, user)
            yield conn


def get_db_session() -> Callable[[TokenUser], AbstractContextManager[Connection]]:
    """Dependency returning user_session (tests override it to stay inside their rolled-back transaction)."""
    return user_session


def get_anon_db() -> Iterator[Connection]:
    """Transaction WITHOUT an application context - only for /auth/login and /health."""
    with get_pool().connection() as conn:
        with conn.transaction():
            yield conn


class Pagination:
    def __init__(self, page: int = Query(1, ge=1, le=100000), size: int = Query(20, ge=1, le=100)):
        self.page = page
        self.size = size
