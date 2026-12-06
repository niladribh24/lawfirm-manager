"""Analysis worker: whose context it runs in, stale-run reclaim, and the party-role CHECK.

Everything runs on the test's single rolled-back connection: get_pool() and the worker pool are
replaced with stand-ins that hand out that connection and run jobs synchronously.
"""
from __future__ import annotations

from contextlib import contextmanager

import pytest
from psycopg import errors as pgerr
from psycopg.types.json import Jsonb

from app import analysis, deps
from app.config import get_settings
from nlp.jobs import reclaim_stale, run_document

from .conftest import bearer, creds, user_for, username_of_lawyer


class _InlinePool:
    """Stands in for both the psycopg pool and the ThreadPoolExecutor."""

    def __init__(self, conn):
        self.conn, self.submitted = conn, []

    @contextmanager
    def connection(self):
        yield self.conn

    def submit(self, fn, *args):
        self.submitted.append((fn.__name__, args))
        fn(*args)


@pytest.fixture
def inline(conn, monkeypatch):
    pool = _InlinePool(conn)
    monkeypatch.setattr(analysis, "get_pool", lambda: pool)
    monkeypatch.setattr(analysis, "_pool", lambda: pool)
    monkeypatch.setattr(analysis.time, "sleep", lambda _s: None)
    monkeypatch.setattr(get_settings(), "nlp_on_upload", True)
    return pool


def _ctx(user):
    return lambda c: deps.set_context(c, user)


def _lead_of_open_civil_case(conn, admin_sql):
    row = admin_sql("SELECT c.case_id, a.lawyer_id FROM legal_case c JOIN case_assignment a USING (case_id) "
                    "WHERE c.case_type = 'Civil' AND c.status <> 'Closed' AND a.role = 'Lead' "
                    "ORDER BY c.case_id LIMIT 1")[0]
    return row["case_id"], user_for(conn, username_of_lawyer(row["lawyer_id"]))


def _status(admin_sql, doc_id):
    return admin_sql("SELECT analysis_status::text AS s FROM document WHERE doc_id = %s", (doc_id,))[0]["s"]


def test_upload_is_analysed_in_the_uploaders_context(client, conn, admin_sql, inline):
    case_id, lawyer = _lead_of_open_civil_case(conn, admin_sql)
    text = (b"AGREEMENT\nThe Supplier shall deliver on or before 03.12.2026 under the Indian Contract Act, 1872.\n"
            b"1. PAYMENT TERMS\n2. ARBITRATION\n")
    r = client.post(f"/cases/{case_id}/documents", headers=bearer(lawyer), data={"doc_type": "Contract"},
                    files={"file": ("supply.txt", text, "text/plain")})
    assert r.status_code == 201, r.text
    doc_id = r.json()["doc_id"]
    assert ("_analyse", (lawyer, doc_id)) in inline.submitted
    assert _status(admin_sql, doc_id) == "Done"
    # every status change was made (and audited) as the uploading lawyer, not as an admin
    who = admin_sql("SELECT DISTINCT changed_by FROM audit_log WHERE table_name = 'document' AND operation = 'UPDATE' "
                    "AND row_pk->>'doc_id' = %s AND old_data->>'analysis_status' <> new_data->>'analysis_status'",
                    (str(doc_id),))
    assert [w["changed_by"] for w in who] == [str(lawyer.user_id)]


def test_worker_cannot_analyse_a_case_the_requester_cannot_write(conn, admin_sql):
    d = admin_sql("SELECT doc_id, case_id FROM document ORDER BY doc_id LIMIT 1")[0]
    doc_id, case_id = d["doc_id"], d["case_id"]
    other = admin_sql("SELECT lawyer_id FROM lawyer WHERE lawyer_id NOT IN "
                      "(SELECT lawyer_id FROM case_assignment WHERE case_id = %s) ORDER BY lawyer_id LIMIT 1",
                      (case_id,))[0]["lawyer_id"]
    outsider = user_for(conn, username_of_lawyer(other))
    admin = user_for(conn, creds("admin")["username"])
    with conn.transaction():
        deps.set_context(conn, admin)
        conn.execute("SELECT request_reanalysis(%s)", (doc_id,))
    with pytest.raises(pgerr.RaiseException, match="not found"):
        run_document(conn, _ctx(outsider), doc_id)
    assert _status(admin_sql, doc_id) == "Pending"


def _make_processing(conn, admin, doc_id, minutes_ago):
    with conn.transaction():
        deps.set_context(conn, admin)
        conn.execute("SELECT request_reanalysis(%s)", (doc_id,))
        assert conn.execute("SELECT start_document_analysis(%s) AS ok", (doc_id,)).fetchone()["ok"]
        conn.execute("UPDATE document SET analysis_started_at = now() - make_interval(mins => %s) WHERE doc_id = %s",
                     (minutes_ago, doc_id))


def test_stale_processing_is_reclaimed(conn, admin_sql):
    admin = user_for(conn, creds("admin")["username"])
    stale, fresh = [r["doc_id"] for r in admin_sql("SELECT doc_id FROM document ORDER BY doc_id LIMIT 2")]
    _make_processing(conn, admin, stale, minutes_ago=6)
    _make_processing(conn, admin, fresh, minutes_ago=1)

    assert reclaim_stale(conn, _ctx(admin), 5) == [stale]
    assert _status(admin_sql, stale) == "Pending" and _status(admin_sql, fresh) == "Processing"
    # the reclaimed document is analysed normally again
    assert run_document(conn, _ctx(admin), stale) == "Done"


def test_reclaim_is_admin_only(conn, busy_lawyer):
    lawyer, _ = busy_lawyer
    with pytest.raises(pgerr.RaiseException):
        reclaim_stale(conn, _ctx(lawyer), 5)


def test_api_startup_sweep_reclaims_and_reanalyses(conn, admin_sql, inline):
    admin = user_for(conn, creds("admin")["username"])
    doc_id = admin_sql("SELECT doc_id FROM document ORDER BY doc_id DESC LIMIT 1")[0]["doc_id"]
    _make_processing(conn, admin, doc_id, minutes_ago=get_settings().nlp_stale_minutes + 1)

    assert analysis.sweep_stale() == [doc_id]
    assert inline.submitted == [("_analyse", (analysis.run_as_admin(), doc_id))]
    assert _status(admin_sql, doc_id) == "Done"


def test_party_role_must_be_a_party_role(conn, admin_sql):
    admin = user_for(conn, creds("admin")["username"])
    doc_id = admin_sql("SELECT doc_id FROM document ORDER BY doc_id LIMIT 1")[0]["doc_id"]
    _make_processing(conn, admin, doc_id, minutes_ago=0)
    result = {"parties": [{"name": "A B", "kind": "PERSON", "role": "Landlord", "role_label": "Landlord"}],
              "dates": [], "sections": [], "citations": [], "clauses": [], "deadlines": []}
    with pytest.raises(pgerr.RaiseException, match="Invalid party role"):
        with conn.transaction():
            deps.set_context(conn, admin)
            conn.execute("SELECT save_nlp_analysis(%s, 'test', %s)", (doc_id, Jsonb(result)))
    result["parties"][0]["role"] = None                  # contract roles: role null, label kept
    with conn.transaction():
        deps.set_context(conn, admin)
        conn.execute("SELECT save_nlp_analysis(%s, 'test', %s)", (doc_id, Jsonb(result)))
    assert _status(admin_sql, doc_id) == "Done"
