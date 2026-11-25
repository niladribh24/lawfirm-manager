from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..db import fetch_all, fetch_one, paged, scalar
from ..deps import ANY_ROLE, Pagination, get_db, require_roles
from ..schemas.common import ERROR_RESPONSES
from ..schemas.enums import InvoiceStatus
from ..schemas.requests import InvoiceCreate, PaymentCreate, TimeEntryCreate
from .common import require_visible_case

router = APIRouter(tags=["billing"], responses=ERROR_RESPONSES)

_INV = """
    SELECT i.invoice_id, i.case_id, c.court_case_no, i.client_id, i.period_start, i.period_end, i.issue_date,
           i.due_date, i.subtotal, i.gst_amount, i.total_amount, i.status,
           coalesce(p.paid, 0) AS amount_paid, i.total_amount - coalesce(p.paid, 0) AS outstanding
    FROM invoice i
    JOIN legal_case c ON c.case_id = i.case_id
    LEFT JOIN (SELECT invoice_id, sum(amount) AS paid FROM payment GROUP BY invoice_id) p ON p.invoice_id = i.invoice_id
"""


# ---- time entries (billable hours) ---------------------------------------------------
@router.get("/cases/{case_id}/time-entries", summary="Billable hours of a case (admin, assigned lawyers)")
def list_time(case_id: int, pg: Pagination = Depends(), _u=Depends(require_roles("admin", "lawyer")),
              db=Depends(get_db)):
    require_visible_case(db, case_id)
    return paged(db, """SELECT t.entry_id, t.work_date, t.hours, t.description, t.lawyer_id,
                               l.fname || ' ' || l.lname AS lawyer_name, l.hourly_rate, t.hours * l.hourly_rate AS amount
                        FROM time_entry t JOIN lawyer l USING (lawyer_id) WHERE t.case_id = %(c)s
                        ORDER BY t.work_date DESC, t.entry_id DESC""", {"c": case_id}, pg.page, pg.size)


@router.post("/cases/{case_id}/time-entries", status_code=201,
             summary="Log billable hours as the logged-in lawyer - calls log_time_entry()")
def log_time(case_id: int, body: TimeEntryCreate, _u=Depends(require_roles("lawyer")), db=Depends(get_db)):
    require_visible_case(db, case_id)
    entry_id = scalar(db, "SELECT log_time_entry(%s, %s, %s, %s::date)",
                      (case_id, body.hours, body.description, body.work_date))
    # same shape as the list rows (plus case_id), so the UI can show the amount straight away
    return fetch_one(db, """SELECT t.entry_id, t.case_id, t.lawyer_id, t.work_date, t.hours, t.description,
                                   l.fname || ' ' || l.lname AS lawyer_name, l.hourly_rate, t.hours * l.hourly_rate AS amount
                            FROM time_entry t JOIN lawyer l USING (lawyer_id) WHERE t.entry_id = %s""", (entry_id,))


# ---- invoices ------------------------------------------------------------------------
@router.post("/cases/{case_id}/invoices", status_code=201,
             summary="Raise an invoice for a billing period (admin) - calls generate_invoice()")
def generate_invoice(case_id: int, body: InvoiceCreate, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    require_visible_case(db, case_id)
    inv_id = scalar(db, "SELECT generate_invoice(%s, %s::date, %s::date)", (case_id, body.period_start, body.period_end))
    return fetch_one(db, f"{_INV} WHERE i.invoice_id = %s", (inv_id,))


@router.get("/invoices", summary="Invoices visible to the caller (RLS: a client sees only their own)")
def list_invoices(pg: Pagination = Depends(), status_: InvoiceStatus | None = Query(None, alias="status"),
                  case_id: int | None = Query(None, gt=0), _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    where, params = ["true"], {}
    if status_:
        where.append("i.status = %(st)s::invoice_status")
        params["st"] = status_.value
    if case_id:
        where.append("i.case_id = %(c)s")
        params["c"] = case_id
    return paged(db, f"{_INV} WHERE {' AND '.join(where)} ORDER BY i.issue_date DESC, i.invoice_id DESC",
                 params, pg.page, pg.size)


@router.get("/invoices/{invoice_id}", summary="Invoice with its payments")
def get_invoice(invoice_id: int, _u=Depends(require_roles(*ANY_ROLE)), db=Depends(get_db)):
    inv = fetch_one(db, f"{_INV} WHERE i.invoice_id = %s", (invoice_id,))
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Invoice {invoice_id} not found")
    inv["payments"] = fetch_all(db, "SELECT payment_no, amount, pay_date, mode FROM payment WHERE invoice_id = %s "
                                    "ORDER BY payment_no", (invoice_id,))
    return inv


@router.post("/invoices/{invoice_id}/payments", status_code=201,
             summary="Record a payment (admin) - calls record_payment() (row lock, overpayment check, status refresh)")
def record_payment(invoice_id: int, body: PaymentCreate, _u=Depends(require_roles("admin")), db=Depends(get_db)):
    if fetch_one(db, "SELECT 1 FROM invoice WHERE invoice_id = %s", (invoice_id,)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Invoice {invoice_id} not found")
    res = fetch_one(db, "SELECT * FROM record_payment(%s, %s, %s::payment_mode, %s::date)",
                    (invoice_id, body.amount, body.mode.value, body.pay_date))
    return {"invoice_id": invoice_id, **res}
