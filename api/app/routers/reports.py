from fastapi import APIRouter, Depends

from ..db import fetch_all, fetch_one, scalar
from ..deps import ANY_ROLE, get_db, require_roles
from ..security import TokenUser

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/dashboard", summary="Dashboard for the caller's role (every number is RLS-filtered)")
def dashboard(user: TokenUser = Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    out = {
        "role": user.role,
        "today": scalar(db, "SELECT app_today()"),
        "cases_by_status": {r["status"]: r["n"] for r in fetch_all(
            db, "SELECT status::text, count(*) AS n FROM legal_case GROUP BY status ORDER BY status")},
        "cases_by_type": {r["case_type"]: r["n"] for r in fetch_all(
            db, "SELECT case_type::text, count(*) AS n FROM legal_case GROUP BY case_type ORDER BY case_type")},
        "documents_pending_analysis": scalar(db, "SELECT count(*) FROM document WHERE analysis_status = 'Pending'"),
        "invoices": fetch_one(db, """
            SELECT count(*) AS total, count(*) FILTER (WHERE status <> 'Paid') AS open,
                   coalesce(sum(total_amount), 0) AS billed FROM invoice"""),
        "totals": fetch_one(db, """
            SELECT (SELECT count(*) FROM legal_case WHERE status <> 'Closed')            AS open_cases,
                   (SELECT count(*) FROM v_upcoming_hearings)                             AS hearings_next_7_days,
                   (SELECT count(*) FROM v_overdue_invoices)                              AS overdue_invoices,
                   (SELECT coalesce(sum(outstanding), 0) FROM v_overdue_invoices)         AS overdue_amount,
                   (SELECT coalesce(sum(total_amount), 0) FROM invoice)                   AS billed,
                   (SELECT coalesce(sum(amount), 0) FROM payment)                         AS collected"""),
        "upcoming_hearings": fetch_all(db, "SELECT * FROM v_upcoming_hearings ORDER BY hearing_date, case_id"),
        "overdue_invoices": fetch_all(db, "SELECT * FROM v_overdue_invoices ORDER BY days_overdue DESC LIMIT 20"),
    }
    if user.role == "admin":
        out["totals"]["active_lawyers"] = scalar(db, "SELECT count(*) FROM app_user WHERE role = 'lawyer' AND is_active")
    if user.role in ("admin", "lawyer"):     # these views read time_entry / firm-wide finance: staff only
        out["caseload_per_lawyer"] = fetch_all(db, "SELECT * FROM v_caseload_per_lawyer ORDER BY active_cases DESC, lawyer_id")
        out["revenue_by_case_type"] = fetch_all(db, "SELECT * FROM v_revenue_by_case_type ORDER BY case_type")
    return out
