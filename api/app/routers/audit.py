from typing import Literal

from fastapi import APIRouter, Depends, Query

from ..db import paged
from ..deps import Pagination, get_db, require_roles

router = APIRouter(prefix="/audit", tags=["audit"])

AuditTable = Literal["legal_case", "case_assignment", "hearing", "document", "invoice", "payment", "app_user",
                     "client", "lawyer"]


@router.get("", summary="Latest audit_log rows (admin, read-only; audit_log itself is append-only)")
def audit_log(pg: Pagination = Depends(), table: AuditTable | None = None,
              operation: Literal["INSERT", "UPDATE", "DELETE"] | None = None,
              _u=Depends(require_roles("admin")), db=Depends(get_db)):
    where, params = ["true"], {}
    if table:
        where.append("a.table_name = %(t)s")
        params["t"] = table
    if operation:
        where.append("a.operation = %(op)s")
        params["op"] = operation
    return paged(db, f"""
        SELECT a.audit_id, a.table_name, a.operation, a.row_pk, a.changed_by, u.username AS changed_by_username,
               u.role AS changed_by_role, a.changed_at, a.old_data, a.new_data
        FROM audit_log a
        LEFT JOIN app_user u ON u.user_id::text = a.changed_by
        WHERE {' AND '.join(where)}
        ORDER BY a.audit_id DESC""", params, pg.page, pg.size)
