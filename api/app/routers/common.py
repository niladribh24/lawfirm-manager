"""Helpers shared by routers."""
from fastapi import HTTPException, status
from psycopg import Connection

from ..db import fetch_one


def require_visible_case(db: Connection, case_id: int) -> dict:
    """404 if the case does not exist OR Row-Level Security hides it from the caller.
    (Deliberately the same answer for both, so ids of other people's cases are not confirmed.)"""
    row = fetch_one(db, "SELECT case_id, court_case_no, case_type, status, client_id FROM legal_case WHERE case_id = %s",
                    (case_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Case {case_id} not found")
    return row


def like_pattern(q: str) -> str:
    """Escape LIKE wildcards in user input, then wrap for a contains-match."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
