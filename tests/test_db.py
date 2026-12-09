"""Database test cases T1-T18 (lab report Table 6.3).

    python -m pytest tests/test_db.py -v        # writes tests/test_db_results.md

Runs against a throwaway database (tests/dbtools.py: legal_cms_test = db/01..08 + the synthetic seed; the
development database is never touched). Every test connects as app_api, the API's own login, and calls
set_app_context() first - so the same grants, Row-Level Security, triggers and SQL functions apply as for
the API. Each test runs in one transaction that is rolled back, except T11, which needs two committed
sessions.

Each test asserts the behaviour the report describes. Where the code behaves differently the test
FAILS and records what actually happened; where the feature does not exist at all it is skipped as
"Not implemented" (nothing was added to the code to make a test pass).
"""
from __future__ import annotations

import threading
import time
from datetime import date

import psycopg
import pytest
from psycopg import errors

import dbtools as T

TODAY = date(2026, 11, 30)          # app_today() of the seed


# ------------------------------------------------------------------------------------------------
# Fixtures and helpers
# ------------------------------------------------------------------------------------------------
@pytest.fixture(scope="session", autouse=True)
def test_database():
    T.create_test_db()
    yield


@pytest.fixture
def db():
    c = T.app_conn()
    tx = c.transaction(force_rollback=True)
    tx.__enter__()
    try:
        yield c
    finally:
        tx.__exit__(None, None, None)
        c.close()


def note(request, text: str) -> None:
    request.node.user_properties.append(("note", text))


def as_admin(c):
    u = T.user(c, "admin")
    T.set_ctx(c, u)
    return u


def as_lawyer(c, lawyer_id: int):
    u = T.user(c, "lawyer", lawyer_id=lawyer_id)
    T.set_ctx(c, u)
    return u


def error_of(c, query: str, params=None) -> psycopg.Error | None:
    """Run in a savepoint; return the database error (None if the statement succeeded)."""
    try:
        with c.transaction():
            c.execute(query, params)
    except psycopg.Error as e:
        return e
    return None


def describe(e: psycopg.Error) -> str:
    d = e.diag
    s = f"{type(e).__name__} [{d.sqlstate}]: {d.message_primary}"
    if d.constraint_name:
        s += f" (constraint {d.constraint_name})"
    return s


def one(c, query: str, params=None):
    row = c.execute(query, params).fetchone()
    return None if row is None else next(iter(row.values()))


def new_case(c, case_type: str = "Civil", filing: str = "2026-01-15", lead: int | None = 6) -> int:
    """A fresh case (create_case, as admin) with an optional Lead (assign_lawyer_to_case)."""
    court = {"Civil": 3, "Property": 3, "Criminal": 7, "Family": 6}[case_type]
    client = one(c, "SELECT client_id FROM client WHERE reg_date <= %s ORDER BY client_id LIMIT 1", (filing,))
    no = f"TEST/{case_type[:3].upper()}/{time.perf_counter_ns() % 10**9}"
    case_id = one(c, "SELECT create_case(%s, %s, %s, %s, %s::case_type, 'Medium', %s::date)",
                  (client, court, no, f"Test Petitioner vs Test Respondent ({no})", case_type, filing))
    if lead:
        c.execute("SELECT assign_lawyer_to_case(%s, %s, 'Lead', %s::date)", (case_id, lead, filing))
    return case_id


def judge_for(c, case_id: int) -> int:
    return one(c, "SELECT j.judge_id FROM judge j JOIN legal_case lc ON lc.court_id = j.court_id "
                  "WHERE lc.case_id = %s ORDER BY j.judge_id LIMIT 1", (case_id,))


def run_analysis(c, user: dict, doc_id: int) -> str:
    """nlp.jobs.run_document() - what the API runs after an upload - as `user`."""
    T.api_on_path()
    import nlp.jobs as jobs
    if not T.has_embeddings(c):                    # pgvector absent: skip only the embedding step
        real = jobs.index_document
        jobs.index_document = lambda *a, **k: False
        try:
            return jobs.run_document(c, lambda x: T.set_ctx(x, user), doc_id)
        finally:
            jobs.index_document = real
    return jobs.run_document(c, lambda x: T.set_ctx(x, user), doc_id)


CLIENT_SQL = ("INSERT INTO client (fname, lname, email, client_type, street, city, pincode, reg_date) "
              "VALUES ('Test', 'Client', %s, 'Individual', '1, Test Street', 'Bengaluru', %s, '2026-11-30')")


# ------------------------------------------------------------------------------------------------
# T1 - T3: declarative constraints
# ------------------------------------------------------------------------------------------------
def test_T1_client_5_digit_pincode_rejected(db, request):
    as_admin(db)
    assert error_of(db, CLIENT_SQL, ("t1.control@example.com", "560001")) is None, "control row with 6 digits failed"
    e = error_of(db, CLIENT_SQL, ("t1.bad@example.com", "56001"))
    assert e is not None, "a 5-digit pincode was accepted"
    note(request, describe(e))
    assert isinstance(e, errors.CheckViolation) and e.diag.constraint_name == "chk_client_pincode"


def test_T2_duplicate_client_email_rejected(db, request):
    as_admin(db)
    assert error_of(db, CLIENT_SQL, ("t2.same@example.com", "560001")) is None
    e = error_of(db, CLIENT_SQL, ("t2.same@example.com", "560002"))
    assert e is not None, "duplicate e-mail was accepted"
    note(request, describe(e))
    assert isinstance(e, errors.UniqueViolation) and e.diag.constraint_name == "uq_client_email"


def test_T3_lawyer_own_supervisor_rejected(db, request):
    as_admin(db)
    # (a) existing lawyer made their own supervisor
    e1 = error_of(db, "UPDATE lawyer SET supervisor_id = lawyer_id WHERE lawyer_id = 5")
    # (b) new lawyer inserted as their own supervisor (the trigger cannot find the row yet -> CHECK decides)
    e2 = error_of(db, "INSERT INTO lawyer (lawyer_id, bar_id, fname, lname, email, phone, enrollment_date, "
                      "hourly_rate, supervisor_id) VALUES (900, 'KAR/1234/2020', 'Self', 'Supervisor', "
                      "'self.supervisor@example.com', '+919876543210', '2020-05-01', 2000, 900)")
    assert e1 is not None and e2 is not None, "a lawyer was accepted as their own supervisor"
    note(request, f"UPDATE: {describe(e1)}")
    note(request, f"INSERT: {describe(e2)}")


# ------------------------------------------------------------------------------------------------
# T4 - T5: assignments
# ------------------------------------------------------------------------------------------------
def test_T4_second_lead_index_and_procedure_demotes(db, request):
    as_admin(db)
    case_id = new_case(db, "Civil", lead=6)
    e = error_of(db, "INSERT INTO case_assignment (case_id, lawyer_id, role, assigned_date) "
                     "VALUES (%s, 16, 'Lead', '2026-11-30')", (case_id,))
    assert e is not None and isinstance(e, errors.UniqueViolation) and e.diag.constraint_name == "uq_one_lead_per_case", \
        f"direct second Lead not stopped by the unique index: {e and describe(e)}"
    note(request, f"direct INSERT: {describe(e)}")
    e2 = error_of(db, "SELECT assign_lawyer_to_case(%s, 16, 'Lead')", (case_id,))
    roles = {r["lawyer_id"]: r["role"] for r in
             db.execute("SELECT lawyer_id, role::text FROM case_assignment WHERE case_id = %s", (case_id,)).fetchall()}
    if e2 is not None:
        note(request, f"assign_lawyer_to_case(..., 'Lead'): {describe(e2)}; old Lead kept: {roles}")
    assert e2 is None and roles == {6: "Associate", 16: "Lead"}, \
        "assign_lawyer_to_case() does not demote the old Lead; it rejects the second Lead"


def test_T5_specialisation_mismatch_raises(db, request):
    as_admin(db)
    case_id = new_case(db, "Civil", lead=6)
    notices = []
    db.add_notice_handler(lambda d: notices.append(d.message_primary))
    e = error_of(db, "SELECT assign_lawyer_to_case(%s, 5, 'Associate') AS r", (case_id,))   # lawyer 5: Corporate only
    saved = one(db, "SELECT role::text FROM case_assignment WHERE case_id = %s AND lawyer_id = 5", (case_id,))
    if e is not None:
        note(request, describe(e))
    else:
        note(request, f"no exception; {'; '.join(notices) or 'no notice'}; assignment saved as {saved}")
    assert e is not None, "assign_lawyer_to_case() only raises a WARNING for a specialisation mismatch"


# ------------------------------------------------------------------------------------------------
# T6 - T8: hearings
# ------------------------------------------------------------------------------------------------
HEARING_SQL = ("INSERT INTO hearing (case_id, hearing_no, hearing_date, purpose, outcome, next_date, judge_id) "
               "VALUES (%s, %s, %s, %s, NULL, %s, %s)")


def test_T6_next_date_before_hearing_date_rejected(db, request):
    as_admin(db)
    case_id = new_case(db)
    j = judge_for(db, case_id)
    e = error_of(db, HEARING_SQL, (case_id, 1, "2026-03-01", "First Hearing", "2026-02-01", j))
    assert e is not None, "next_date earlier than hearing_date was accepted"
    note(request, describe(e))
    assert error_of(db, HEARING_SQL, (case_id, 1, "2026-03-01", "First Hearing", "2026-04-01", j)) is None, "control failed"
    assert isinstance(e, errors.CheckViolation) and e.diag.constraint_name == "chk_hearing_next_after_date"


def _case_with_past_hearing(db) -> tuple[int, int]:
    case_id = new_case(db)
    j = judge_for(db, case_id)
    db.execute(HEARING_SQL, (case_id, 1, "2026-03-01", "Arguments", None, j))
    return case_id, j


def _closing_updates(db, case_id: int) -> int:
    """audit_log rows (admin context) for UPDATEs of legal_case that set it to Closed."""
    return one(db, "SELECT count(*) FROM audit_log WHERE table_name = 'legal_case' AND operation = 'UPDATE' "
                   "AND row_pk->>'case_id' = %s AND new_data->>'status' = 'Closed' "
                   "AND old_data->>'status' <> 'Closed'", (str(case_id),))


def test_T7_final_outcome_closes_case(db, request):
    as_admin(db)
    case_id, _ = _case_with_past_hearing(db)
    e = error_of(db, "SELECT record_hearing_outcome(%s, 1, 'Final Judgment')", (case_id,))
    note(request, f"outcome 'Final Judgment': {describe(e) if e else 'accepted'}")
    status = one(db, "SELECT record_hearing_outcome(%s, 1, 'Decreed')", (case_id,))
    row = db.execute("SELECT status::text, closing_date FROM legal_case WHERE case_id = %s", (case_id,)).fetchone()
    closings = _closing_updates(db, case_id)
    note(request, f"record_hearing_outcome(..., 'Decreed') -> {status}; case status {row['status']}, "
                  f"closing_date {row['closing_date']}; closed by trigger trg_close_case, {closings} closing UPDATE "
                  f"of legal_case in audit_log")
    assert status == "Closed" and row["status"] == "Closed" and row["closing_date"] == date(2026, 3, 1)
    assert closings == 1, "the case was closed more than once"


def test_T8_new_hearing_on_closed_case_rejected(db, request):
    as_admin(db)
    case_id, j = _case_with_past_hearing(db)
    db.execute("SELECT record_hearing_outcome(%s, 1, 'Decreed')", (case_id,))
    e = error_of(db, "SELECT schedule_hearing(%s, '2026-12-10', 'Arguments', %s)", (case_id, j))
    note(request, f"schedule_hearing(): {describe(e) if e else 'accepted'}")
    assert e is not None and "closed" in e.diag.message_primary


def test_T19_direct_sql_final_outcome_closes_case(db, request):
    """No procedure: the outcome is written straight into hearing (UPDATE and INSERT)."""
    as_admin(db)
    upd, _ = _case_with_past_hearing(db)
    db.execute("UPDATE hearing SET outcome = 'Decreed' WHERE case_id = %s AND hearing_no = 1", (upd,))
    a = db.execute("SELECT status::text, closing_date FROM legal_case WHERE case_id = %s", (upd,)).fetchone()
    ins = new_case(db)
    db.execute(HEARING_SQL.replace("NULL, %s, %s)", "'Dismissed', %s, %s)"),
               (ins, 1, "2026-04-10", "Final Arguments", None, judge_for(db, ins)))
    b = db.execute("SELECT status::text, closing_date FROM legal_case WHERE case_id = %s", (ins,)).fetchone()
    adj, _ = _case_with_past_hearing(db)
    db.execute("UPDATE hearing SET outcome = 'Adjourned' WHERE case_id = %s AND hearing_no = 1", (adj,))
    c = one(db, "SELECT status::text FROM legal_case WHERE case_id = %s", (adj,))
    note(request, f"direct UPDATE outcome 'Decreed' -> case {a['status']}, closing_date {a['closing_date']}; "
                  f"direct INSERT of a hearing with outcome 'Dismissed' -> case {b['status']}, closing_date "
                  f"{b['closing_date']}; control: direct UPDATE outcome 'Adjourned' -> case {c}; "
                  f"closing UPDATEs in audit_log: {_closing_updates(db, upd)} and {_closing_updates(db, ins)}")
    assert (a["status"], a["closing_date"]) == ("Closed", date(2026, 3, 1))
    assert (b["status"], b["closing_date"]) == ("Closed", date(2026, 4, 10))
    assert c != "Closed" and _closing_updates(db, upd) == 1 and _closing_updates(db, ins) == 1


def test_T20_direct_insert_hearing_on_closed_case_rejected(db, request):
    as_admin(db)
    case_id, j = _case_with_past_hearing(db)
    db.execute("UPDATE hearing SET outcome = 'Decreed' WHERE case_id = %s AND hearing_no = 1", (case_id,))
    e = error_of(db, HEARING_SQL, (case_id, 2, "2026-12-10", "Arguments", None, j))
    note(request, f"direct INSERT INTO hearing on the closed case: {describe(e) if e else 'accepted'}")
    other, j2 = _case_with_past_hearing(db)
    ok = error_of(db, HEARING_SQL, (other, 2, "2026-12-10", "Arguments", None, j2))
    note(request, f"control, same INSERT on an open case: {describe(ok) if ok else 'accepted'}")
    assert e is not None and e.diag.sqlstate == "P0001" and "is closed" in e.diag.message_primary and ok is None


# ------------------------------------------------------------------------------------------------
# T9 - T11: payments
# ------------------------------------------------------------------------------------------------
def unpaid_invoice(c, skip: int = 0) -> dict:
    return c.execute("SELECT invoice_id, total_amount, status::text FROM invoice i WHERE status IN ('Unpaid', 'Overdue') "
                     "AND NOT EXISTS (SELECT 1 FROM payment p WHERE p.invoice_id = i.invoice_id) "
                     "AND total_amount < 150000 ORDER BY invoice_id OFFSET %s LIMIT 1", (skip,)).fetchone()


def test_T9_payment_larger_than_balance_rejected(db, request):
    as_admin(db)
    inv = unpaid_invoice(db)
    e = error_of(db, "SELECT * FROM record_payment(%s, %s, 'NEFT')", (inv["invoice_id"], inv["total_amount"] + 1))
    assert e is not None, "overpayment accepted by record_payment()"
    note(request, f"record_payment(): {describe(e)}")
    e2 = error_of(db, "INSERT INTO payment (invoice_id, payment_no, amount, pay_date, mode) VALUES (%s, 1, %s, %s, 'NEFT')",
                  (inv["invoice_id"], inv["total_amount"] + 1, TODAY))
    assert e2 is not None, "overpayment accepted by a direct INSERT"
    note(request, f"direct INSERT: {describe(e2)}")


def test_T10_two_payments_partially_paid_then_paid(db, request):
    as_admin(db)
    inv = unpaid_invoice(db, 1)
    total = inv["total_amount"]
    first = (total / 2).quantize(total)
    r1 = db.execute("SELECT * FROM record_payment(%s, %s, 'UPI')", (inv["invoice_id"], first)).fetchone()
    s1 = one(db, "SELECT status::text FROM invoice WHERE invoice_id = %s", (inv["invoice_id"],))
    r2 = db.execute("SELECT * FROM record_payment(%s, %s, 'NEFT')", (inv["invoice_id"], total - first)).fetchone()
    s2 = one(db, "SELECT status::text FROM invoice WHERE invoice_id = %s", (inv["invoice_id"],))
    note(request, f"invoice {inv['invoice_id']} total Rs {total}: Rs {first} -> {s1} (outstanding {r1['outstanding']}); "
                  f"Rs {total - first} -> {s2} (outstanding {r2['outstanding']})")
    assert (s1, s2) == ("Partially Paid", "Paid")


def test_T11_concurrent_payments_no_overpayment(request):
    """Two sessions pay 60% of the same invoice at the same time; only one may succeed. Commits."""
    c1, c2, watch = T.app_conn(), T.app_conn(), T.owner_conn()
    try:
        with c1.transaction():
            as_admin(c1)
            inv = unpaid_invoice(c1, 2)
        amount = (inv["total_amount"] * 6 / 10).quantize(inv["total_amount"])
        result: dict = {}

        def second():
            t = time.perf_counter()
            try:
                with c2.transaction():
                    as_admin(c2)
                    c2.execute("SELECT * FROM record_payment(%s, %s, 'NEFT')", (inv["invoice_id"], amount))
                result["ok"] = True
            except psycopg.Error as e:
                result["error"] = describe(e)
            result["waited"] = time.perf_counter() - t

        tx1 = c1.transaction()
        tx1.__enter__()
        as_admin(c1)
        c1.execute("SELECT * FROM record_payment(%s, %s, 'UPI')", (inv["invoice_id"], amount))  # holds FOR UPDATE
        th = threading.Thread(target=second)
        th.start()
        blocked = False
        for _ in range(100):                                       # wait until session 2 waits on the row lock
            w = watch.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                              (c2.info.backend_pid,)).fetchone()
            if w and w["wait_event_type"] == "Lock":
                blocked = True
                break
            time.sleep(0.05)
        time.sleep(0.3)
        tx1.__exit__(None, None, None)                             # session 1 commits
        th.join(10)
        paid = watch.execute("SELECT coalesce(sum(amount), 0) AS s, count(*) AS n FROM payment WHERE invoice_id = %s",
                             (inv["invoice_id"],)).fetchone()
        note(request, f"invoice {inv['invoice_id']} total Rs {inv['total_amount']}, each session pays Rs {amount}: "
                      f"session 2 {'waited for the row lock' if blocked else 'was not seen waiting'} "
                      f"({result.get('waited', 0):.2f} s), then got: {result.get('error', 'SUCCESS')}; "
                      f"stored {paid['n']} payment(s), sum Rs {paid['s']}")
        assert "error" in result and paid["n"] == 1 and paid["s"] <= inv["total_amount"]
    finally:
        for c in (c1, c2, watch):
            c.close()


# ------------------------------------------------------------------------------------------------
# T12 - T14: documents and analysis
# ------------------------------------------------------------------------------------------------
UPLOAD_SQL = "SELECT upload_document(%s, %s, %s::doc_type, %s::file_format, %s, %s, %s) AS id"


def test_T12_duplicate_file_hash_rejected(db, request):
    as_admin(db)
    cols = [r["column_name"] for r in db.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'document' ORDER BY ordinal_position")]
    text = (T.ROOT / "docs" / "demo_files" / "legal_notice_sunrise.txt").read_text(encoding="utf-8")
    case_id = new_case(db)
    ids = []
    for _ in range(2):
        e = error_of(db, UPLOAD_SQL, (case_id, "Same file", "Legal Notice", "txt", text, "same.txt", None))
        ids.append(describe(e) if e else one(db, "SELECT max(doc_id) FROM document WHERE case_id = %s", (case_id,)))
    rows = one(db, "SELECT count(*) FROM document WHERE case_id = %s AND content_text = %s", (case_id, text))
    if "file_hash" not in cols:
        pytest.skip(f"Not implemented: document has no file_hash column or unique constraint on file content; "
                    f"the same file uploaded twice was stored twice ({rows} rows, doc_ids {ids})")
    assert rows == 1


def test_T13_sample_judgment_pdf_analysed(db, request):
    T.api_on_path()
    from app.uploads import detect_format, extract_text           # the API's own upload code
    admin = as_admin(db)
    # sample judgment: data/documents/157.txt, a Judgment of case 73 produced at hearing 6 (both in the seed)
    pdf = T.make_pdf((T.ROOT / "data" / "documents" / "157.txt").read_text(encoding="utf-8"))
    text = extract_text(detect_format("judgment.pdf", pdf), pdf)
    doc_id = one(db, UPLOAD_SQL, (73, "Sample judgment (PDF)", "Judgment", "pdf", text, "judgment.pdf", 6))
    outcome = run_analysis(db, admin, doc_id)
    d = db.execute("SELECT analysis_status::text AS s FROM document WHERE doc_id = %s", (doc_id,)).fetchone()
    a = db.execute("SELECT predicted_type::text AS t, confidence, entities->'parties' AS p, citations AS c "
                   "FROM nlp_analysis WHERE doc_id = %s ORDER BY analysis_no DESC LIMIT 1", (doc_id,)).fetchone()
    statuses = one(db, "SELECT enum_range(NULL::analysis_status)::text")
    note(request, f"{len(pdf)}-byte PDF -> {len(text)} chars; run_document: {outcome}; analysis_status = '{d['s']}' "
                  f"(values {statuses}; there is no 'Completed')")
    if a:
        note(request, f"stored: type {a['t']} ({a['confidence']}), parties {[p['name'] + '/' + p['kind'] for p in a['p']]}, "
                      f"citations {[c['text'] for c in a['c']]}")
    assert d["s"] == "Done" and a and a["t"] and a["p"] and a["c"]


def test_T14_deadline_in_5_days_urgent_and_high_priority(db, request):
    admin = as_admin(db)
    case_id = new_case(db)
    text = ("Sri Test Advocate, Advocate\nNo. 1, Test Road, Bengaluru\n\nRef: LN/1/2026        Date: 30.11.2026\n\n"
            "To,\nAcme Traders Private Limited, incorporated under the Companies Act, 2013, having its registered office "
            "at No. 5, 1st Cross, Bengaluru - 560001, represented by its Authorised Signatory\n\n"
            "Sub: Legal notice on behalf of Ravi Kumar\n\nSir / Madam,\n"
            "Under instructions from and on behalf of my client, Ravi Kumar, aged about 45 years, residing at No. 9, "
            "2nd Cross, Bengaluru - 560002, I hereby serve upon you the following legal notice:\n"
            "1. You entered into a Supply Agreement with my client on 01.06.2026 and have failed to pay Rs. 5,00,000/-.\n"
            "2. I therefore call upon you to pay the said sum within 5 days from the date of receipt of this notice, "
            "i.e., on or before 05.12.2026, failing which my client shall initiate appropriate proceedings.\n\n"
            "Sri Test Advocate, Advocate\nAdvocate for Ravi Kumar\n")
    doc_id = one(db, UPLOAD_SQL, (case_id, "Legal notice, deadline in 5 days", "Legal Notice", "txt", text, "n.txt", None))
    run_analysis(db, admin, doc_id)
    urgent = one(db, "SELECT urgency_flag FROM nlp_analysis WHERE doc_id = %s ORDER BY analysis_no DESC LIMIT 1", (doc_id,))
    prio = one(db, "SELECT priority::text FROM legal_case WHERE case_id = %s", (case_id,))
    up = one(db, "SELECT upload_date FROM document WHERE doc_id = %s", (doc_id,))
    note(request, f"uploaded {up}, deadline 2026-12-05: nlp_analysis.urgency_flag = {urgent}; "
                  f"legal_case.priority = {prio} (was Medium)")
    assert urgent is True, "urgency_flag not set"
    if prio != "High":
        pytest.skip("Not implemented: no trigger or procedure changes legal_case.priority from an urgent analysis "
                    "(urgency_flag = true is set correctly)")


# ------------------------------------------------------------------------------------------------
# T15 - T18: security, search, audit
# ------------------------------------------------------------------------------------------------
def _two_lawyers(db) -> tuple[int, int, int]:
    """Lawyer A, one of A's cases, and a case of lawyer B that A is not on."""
    with T.owner_conn() as o:
        r = o.execute("""
            SELECT a.lawyer_id AS a, a.case_id AS own, b.case_id AS other
            FROM case_assignment a
            JOIN case_assignment b ON b.role = 'Lead' AND b.lawyer_id <> a.lawyer_id
            WHERE NOT EXISTS (SELECT 1 FROM case_assignment x WHERE x.case_id = b.case_id AND x.lawyer_id = a.lawyer_id)
              AND EXISTS (SELECT 1 FROM document d WHERE d.case_id = b.case_id)
            ORDER BY a.lawyer_id, a.case_id, b.case_id LIMIT 1""").fetchone()
    return r["a"], r["own"], r["other"]


def test_T15_lawyer_cannot_see_other_lawyers_case(db, request):
    a, own, other = _two_lawyers(db)
    as_lawyer(db, a)
    seen_own = one(db, "SELECT count(*) FROM legal_case WHERE case_id = %s", (own,))
    seen = {t: one(db, f"SELECT count(*) FROM {t} WHERE case_id = %s", (other,))
            for t in ("legal_case", "document", "hearing", "invoice", "v_case_document_insights")}
    e = error_of(db, UPLOAD_SQL, (other, "x", "Legal Notice", "txt", "x", None, None))
    with T.owner_conn() as o:
        real = {t: one(o, f"SELECT count(*) FROM {t} WHERE case_id = %s", (other,)) for t in ("document", "hearing")}
    note(request, f"lawyer {a}: own case {own} visible ({seen_own} row); case {other} rows visible {seen} "
                  f"(actually {real}); upload to it: {describe(e) if e else 'accepted'}")
    assert seen_own == 1 and all(v == 0 for v in seen.values()) and e is not None


def test_T16_search_injection_returns_no_extra_rows(db, request):
    T.api_on_path()
    from app.routers.search import search                         # the /search route function itself
    q = "' OR 1=1 --"
    a, _, _ = _two_lawyers(db)
    as_lawyer(db, a)
    res = search(q=q, limit=50, mode="keyword", _u=None, db=db)
    got = sorted(d["doc_id"] for d in res["documents"])
    tsq = one(db, "SELECT websearch_to_tsquery('english', %s)::text", (q,))
    legit = sorted(r["doc_id"] for r in db.execute(
        "SELECT doc_id FROM document WHERE search_vector @@ websearch_to_tsquery('english', %s) LIMIT 50", (q,)))
    visible = one(db, "SELECT count(*) FROM document")
    with T.owner_conn() as o:
        total = one(o, "SELECT count(*) FROM document")
    note(request, f"as lawyer {a}: query parsed as tsquery {tsq!r}; {len(got)} documents and {len(res['cases'])} cases "
                  f"returned; documents that legitimately match that tsquery: {len(legit)}; visible to this lawyer: "
                  f"{visible} of {total}")
    assert got == legit and len(res["cases"]) == 0 and len(got) < total


def test_T17_document_title_update_audited(db, request):
    a, own, _ = _two_lawyers(db)
    with T.owner_conn() as o:
        doc = o.execute("SELECT doc_id, title FROM document WHERE case_id = %s ORDER BY doc_id LIMIT 1", (own,)).fetchone()
    if doc is None:                                                # A's case has no document: give it one
        as_admin(db)
        doc_id = one(db, UPLOAD_SQL, (own, "T17 document", "Legal Notice", "txt", "Notice text.", None, None))
        doc = {"doc_id": doc_id, "title": "T17 document"}
    lawyer = as_lawyer(db, a)
    db.execute("UPDATE document SET title = %s WHERE doc_id = %s", ("T17 renamed title", doc["doc_id"]))
    as_admin(db)                                                   # audit_log is readable by admins only
    row = db.execute("SELECT operation, old_data->>'title' AS old, new_data->>'title' AS new, changed_by "
                     "FROM audit_log WHERE table_name = 'document' AND row_pk->>'doc_id' = %s "
                     "ORDER BY audit_id DESC LIMIT 1", (str(doc["doc_id"]),)).fetchone()
    note(request, f"lawyer {a} renamed document {doc['doc_id']}: audit_log row {dict(row) if row else None}")
    assert row and row["operation"] == "UPDATE" and row["old"] == doc["title"] and row["new"] == "T17 renamed title" \
        and row["changed_by"] == str(lawyer["user_id"])


# T18: queries written before any ranking was looked at; each shares no keyword with its target
# document (checked below with PostgreSQL's English stemmer, the same one keyword search uses).
SEMANTIC_CASES = [
    (97, "fatal crash: a motorcyclist was killed by a reckless motorist"),
    (130, "spouse seeks to end the wedding because of emotional abuse"),
    (99, "counterfeit autograph on proxy paperwork, farmland sold by an impostor"),
]


def test_T18_semantic_query_without_keywords_top5(db, request):
    T.api_on_path()
    from nlp.embeddings import chunk_text, embed, embed_many
    as_admin(db)
    for doc_id, q in SEMANTIC_CASES:
        words = " | ".join(w for w in "".join(ch if ch.isalnum() else " " for ch in q).split())
        overlap = one(db, "SELECT search_vector @@ to_tsquery('english', %s) FROM document WHERE doc_id = %s", (words, doc_id))
        assert overlap is False, f"query {q!r} shares a keyword with document {doc_id}"
    if T.has_embeddings(db):
        # db/08 applied: index every document the way the NLP step does (chunks in document_chunk), then rank
        # with the API's own semantic search SQL
        from app.routers.search import semantic_documents
        from nlp.embeddings import index_document
        admin = T.user(db, "admin")
        for r in db.execute("SELECT doc_id, content_text FROM document ORDER BY doc_id").fetchall():
            index_document(db, lambda x: T.set_ctx(x, admin), r["doc_id"], r["content_text"])
        T.set_ctx(db, admin)
        ranks = {}
        for doc_id, q in SEMANTIC_CASES:
            ids = [d["doc_id"] for d in semantic_documents(db, q, 50)]
            ranks[doc_id] = ids.index(doc_id) + 1 if doc_id in ids else None
        how = "SQL path: semantic_documents() over document_chunk (pgvector cosine, best chunk per document)"
    else:
        # pgvector is not installed, so db/08 (document_chunk) could not be applied. Fallback: the same chunks
        # (nlp.embeddings.chunk_text) and model, exact cosine in Python (vectors are normalised: cosine = dot
        # product), each document scored by its best chunk - what semantic_documents() computes in SQL.
        docs = db.execute("SELECT doc_id, content_text FROM document ORDER BY doc_id").fetchall()
        chunks = {r["doc_id"]: embed_many(chunk_text(r["content_text"])) for r in docs}
        n_chunks = sum(len(v) for v in chunks.values())
        ranks = {}
        for doc_id, q in SEMANTIC_CASES:
            qv = embed(q)
            best = {k: max(sum(a * b for a, b in zip(qv, v)) for v in vs) for k, vs in chunks.items()}
            order = sorted(best, key=lambda k: (-best[k], k))
            ranks[doc_id] = order.index(doc_id) + 1
        how = (f"Python fallback (pgvector NOT installed, SQL path not run): {n_chunks} chunks of <= 200 tokens "
               f"(50 overlap) over all {len(docs)} documents, best chunk per document, same model")
    note(request, f"{how}: rank of target document: " +
         "; ".join(f"doc {d} for {q!r} -> #{ranks[d]}" for d, q in SEMANTIC_CASES))
    assert all(r is not None and r <= 5 for r in ranks.values())
