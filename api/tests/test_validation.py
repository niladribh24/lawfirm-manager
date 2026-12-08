"""The validation layers: Pydantic (source=api) vs PostgreSQL (source=database)."""
from datetime import timedelta

import pytest

from app.schemas.enums import DB_ENUMS

from .conftest import assert_error, lead_headers


def test_enums_match_database(conn):
    rows = conn.execute("""SELECT t.typname, array_agg(e.enumlabel ORDER BY e.enumsortorder) AS labels
                           FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid GROUP BY t.typname""").fetchall()
    db = {r["typname"]: r["labels"] for r in rows}
    for name, cls in DB_ENUMS.items():
        assert [m.value for m in cls] == db[name], name


# ---------------------------------------------------------------- layer 2: Pydantic
def test_pydantic_rejects_bad_pincode_and_phone(client, admin):
    body = {"client_type": "Individual", "fname": "Ravi", "lname": "Rao", "email": "ravi.rao@example.com",
            "street": "No. 1, 2nd Cross", "city": "Mysuru", "pincode": "57001", "phones": ["+919812345678"]}
    err = assert_error(client.post("/clients", json=body, headers=admin), 422, "api", "validation_error")
    assert err["field"] == "pincode"
    body.update(pincode="570001", phones=["9812345678"])
    assert assert_error(client.post("/clients", json=body, headers=admin), 422, "api")["field"].startswith("phones")


def test_pydantic_rejects_half_hour_violation_and_extra_fields(client, admin_sql, conn):
    case_id = admin_sql("SELECT case_id FROM legal_case WHERE status <> 'Closed' ORDER BY case_id LIMIT 1")[0]["case_id"]
    h = lead_headers(conn, admin_sql, case_id)
    err = assert_error(client.post(f"/cases/{case_id}/time-entries", json={"hours": "0.3", "description": "Call"},
                                   headers=h), 422, "api", "validation_error")
    assert err["field"] == "hours"
    err = assert_error(client.post(f"/cases/{case_id}/time-entries",
                                   json={"hours": "1.5", "description": "Call", "lawyer_id": 1}, headers=h), 422, "api")
    assert err["field"] == "lawyer_id"                         # extra='forbid'


def test_pydantic_date_order(client, admin):
    err = assert_error(client.post("/cases/1/invoices", json={"period_start": "2026-10-31", "period_end": "2026-10-01"},
                                   headers=admin), 422, "api")
    assert "period_end" in err["message"]
    assert_error(client.patch("/cases/1", json={"status": "Closed"}, headers=admin), 422, "api",
                 contains="closing_date is required")


def test_pydantic_rejects_bad_enum_and_amount(client, admin):
    assert_error(client.get("/cases?status=Pending", headers=admin), 422, "api")
    assert_error(client.post("/invoices/1/payments", json={"amount": "-5", "mode": "UPI"}, headers=admin), 422, "api")
    assert_error(client.post("/invoices/1/payments", json={"amount": "10.005", "mode": "UPI"}, headers=admin), 422, "api")
    assert_error(client.post("/invoices/1/payments", json={"amount": "10", "mode": "Bitcoin"}, headers=admin), 422, "api")


# ---------------------------------------------------------------- layer 3: PostgreSQL
def test_db_rejects_hearing_before_filing_date(client, admin, admin_sql):
    c = admin_sql("""SELECT c.case_id, c.filing_date, j.judge_id FROM legal_case c JOIN judge j USING (court_id)
                     WHERE c.status <> 'Closed' ORDER BY c.case_id LIMIT 1""")[0]
    body = {"hearing_date": str(c["filing_date"] - timedelta(days=1)), "purpose": "Evidence", "judge_id": c["judge_id"]}
    err = assert_error(client.post(f"/cases/{c['case_id']}/hearings", json=body, headers=admin), 422, "database",
                       "business_rule_violation", "after the filing date")
    assert err["hint"]


def test_db_rejects_second_lead(client, admin, admin_sql):
    case_id = admin_sql("SELECT case_id FROM legal_case WHERE status <> 'Closed' ORDER BY case_id LIMIT 1")[0]["case_id"]
    other = admin_sql("SELECT lawyer_id FROM lawyer WHERE lawyer_id NOT IN "
                      "(SELECT lawyer_id FROM case_assignment WHERE case_id = %s) LIMIT 1", (case_id,))[0]["lawyer_id"]
    assert_error(client.post(f"/cases/{case_id}/assignments", json={"lawyer_id": other, "role": "Lead"}, headers=admin),
                 422, "database", "business_rule_violation", "already has a Lead")


def test_db_rejects_overpayment(client, admin):
    inv = next(i for i in client.get("/invoices?status=Overdue&size=1", headers=admin).json()["items"])
    too_much = f"{float(inv['outstanding']) + 1:.2f}"
    assert_error(client.post(f"/invoices/{inv['invoice_id']}/payments", json={"amount": too_much, "mode": "NEFT"},
                             headers=admin), 422, "database", "business_rule_violation", "Overpayment")


def test_db_rejects_closing_before_filing_with_check_constraint(client, admin, admin_sql):
    c = admin_sql("SELECT case_id, filing_date FROM legal_case WHERE status <> 'Closed' ORDER BY case_id LIMIT 1")[0]
    body = {"status": "Closed", "closing_date": str(c["filing_date"] - timedelta(days=3))}
    err = assert_error(client.patch(f"/cases/{c['case_id']}", json=body, headers=admin), 422, "database", "check_violation")
    assert err["field"] == "chk_case_closing_after_filing"


def test_db_unique_violation_is_409(client, admin, admin_sql):
    existing = admin_sql("SELECT email FROM client ORDER BY client_id LIMIT 1")[0]["email"]
    body = {"client_type": "Individual", "fname": "Dup", "lname": "Licate", "email": existing,
            "street": "No. 1, 2nd Cross", "city": "Mysuru", "pincode": "570001", "phones": ["+919812345678"]}
    assert_error(client.post("/clients", json=body, headers=admin), 409, "database", "unique_violation")


def test_db_rejects_unknown_client_in_create_case(client, admin):
    body = {"client_id": 99999, "court_id": 3, "court_case_no": "O.S. 4242/2026", "title": "X vs Y", "case_type": "Civil"}
    assert_error(client.post("/cases", json=body, headers=admin), 422, "database", contains="does not exist")


def test_db_rejects_cash_over_limit(client, admin, admin_sql):
    inv = admin_sql("""SELECT i.invoice_id FROM invoice i WHERE i.status <> 'Paid' AND i.total_amount -
                         coalesce((SELECT sum(amount) FROM payment p WHERE p.invoice_id = i.invoice_id), 0) >= 200000
                       ORDER BY i.invoice_id LIMIT 1""")
    if not inv:
        pytest.skip("no invoice with >= Rs 2,00,000 outstanding in this dataset")
    assert_error(client.post(f"/invoices/{inv[0]['invoice_id']}/payments", json={"amount": "200000.00", "mode": "Cash"},
                             headers=admin), 422, "database", contains="Cash")


def test_db_rejects_hearing_in_the_past_but_api_accepts_the_shape(client, admin, admin_sql):
    """Same request shape passes Pydantic; only the DB knows 'today' (app_today() = 2026-11-30)."""
    c = admin_sql("""SELECT c.case_id, j.judge_id, (SELECT max(hearing_date) FROM hearing h WHERE h.case_id = c.case_id) AS last
                     FROM legal_case c JOIN judge j USING (court_id) WHERE c.status = 'Open' ORDER BY c.case_id LIMIT 1""")[0]
    body = {"hearing_date": "2026-11-29", "purpose": "Evidence", "judge_id": c["judge_id"]}
    assert_error(client.post(f"/cases/{c['case_id']}/hearings", json=body, headers=admin), 422, "database",
                 contains="in the past")


def test_nul_character_is_a_clean_422_not_a_500(client, admin):
    """PostgreSQL text cannot hold U+0000; psycopg refuses such a value before sending it (DataError with
    no SQLSTATE). That is bad input, so it must be a 422 - in a JSON body, a query string or a login form."""
    body = {"client_type": "Individual", "fname": "Nul", "lname": "Probe", "email": "nul.probe@example.com",
            "street": "1 MG Road", "city": "Benga\u0000luru", "pincode": "560001", "phones": ["+919876543210"]}
    assert_error(client.post("/clients", json=body, headers=admin), 422, "api", "invalid_value", contains="NUL")
    for mode in ("keyword", "semantic"):
        assert_error(client.get("/search", params={"q": "lease\x00 agreement", "mode": mode}, headers=admin),
                     422, "api", "invalid_value")
    assert_error(client.get("/cases", params={"q": "ab\x00c"}, headers=admin), 422, "api", "invalid_value")
    assert_error(client.post("/auth/login", data={"username": "adm\x00in", "password": "x"}), 422, "api", "invalid_value")
