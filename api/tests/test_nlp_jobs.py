"""Analysis worker: whose context it runs in, stale-run reclaim, the claim-token race guard, and the
party-role CHECK.

Everything runs on the test's single rolled-back connection: get_pool() and the worker pool are
replaced with stand-ins that hand out that connection and run jobs synchronously.
"""
from __future__ import annotations

import pytest
from psycopg import errors as pgerr

import nlp.jobs
from psycopg.types.json import Jsonb

from app import analysis, deps
from app.config import get_settings
from nlp.jobs import reclaim_stale, run_document

from .conftest import bearer, creds, user_for, username_of_lawyer


def _ctx(user):
    return lambda c: deps.set_context(c, user)


def _lead_of_open_civil_case(conn, admin_sql):
    row = admin_sql("SELECT c.case_id, a.lawyer_id FROM legal_case c JOIN case_assignment a USING (case_id) "
                    "WHERE c.case_type = 'Civil' AND c.status <> 'Closed' AND a.role = 'Lead' "
                    "ORDER BY c.case_id LIMIT 1")[0]
    return row["case_id"], user_for(conn, username_of_lawyer(row["lawyer_id"]))


def _doc_and_its_lead(conn, admin_sql):
    """The first document of an open case, and that case's lead lawyer."""
    row = admin_sql("SELECT d.doc_id, a.lawyer_id FROM document d JOIN legal_case c USING (case_id) "
                    "JOIN case_assignment a ON a.case_id = c.case_id AND a.role = 'Lead' "
                    "WHERE c.status <> 'Closed' ORDER BY d.doc_id LIMIT 1")[0]
    return row["doc_id"], user_for(conn, username_of_lawyer(row["lawyer_id"]))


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
    req = admin_sql("SELECT analysis_requested_by AS u FROM document WHERE doc_id = %s", (doc_id,))[0]["u"]
    assert req == lawyer.user_id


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


def _make_processing(conn, user, doc_id, minutes_ago, admin=None):
    """`user` queues and starts a run of doc_id; returns its claim token. The run is then aged
    `minutes_ago` (by `admin`, default `user`)."""
    with conn.transaction():
        deps.set_context(conn, user)
        conn.execute("SELECT request_reanalysis(%s)", (doc_id,))
        claim = conn.execute("SELECT start_document_analysis(%s) AS c", (doc_id,)).fetchone()["c"]
        assert claim is not None
    _age(conn, admin or user, doc_id, minutes_ago)
    return claim


def _age(conn, admin, doc_id, minutes_ago):
    with conn.transaction():
        deps.set_context(conn, admin)
        conn.execute("UPDATE document SET analysis_started_at = now() - make_interval(mins => %s) WHERE doc_id = %s",
                     (minutes_ago, doc_id))


RESULT = {"parties": [], "dates": [], "sections": [], "citations": [], "clauses": [], "deadlines": []}


def test_stale_processing_is_reclaimed(conn, admin_sql):
    admin = user_for(conn, creds("admin")["username"])
    stale, fresh = [r["doc_id"] for r in admin_sql("SELECT doc_id FROM document ORDER BY doc_id LIMIT 2")]
    _make_processing(conn, admin, stale, minutes_ago=6)
    _make_processing(conn, admin, fresh, minutes_ago=1)

    assert [r["doc_id"] for r in reclaim_stale(conn, _ctx(admin), 5)] == [stale]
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
    assert inline.submitted == [("_analyse", (analysis.run_as_admin(), doc_id))]   # an admin queued it
    assert _status(admin_sql, doc_id) == "Done"


def test_reclaimed_run_is_retried_as_its_requester(conn, admin_sql, inline):
    doc_id, lawyer = _doc_and_its_lead(conn, admin_sql)
    admin = user_for(conn, creds("admin")["username"])
    _make_processing(conn, lawyer, doc_id, get_settings().nlp_stale_minutes + 1, admin=admin)

    assert analysis.sweep_stale() == [doc_id]
    assert inline.submitted == [("_analyse", (lawyer, doc_id))]                   # not the sweeping admin
    assert _status(admin_sql, doc_id) == "Done"
    who = admin_sql("SELECT changed_by FROM audit_log WHERE table_name = 'document' AND operation = 'UPDATE' "
                    "AND row_pk->>'doc_id' = %s AND new_data->>'analysis_status' = 'Done' "
                    "ORDER BY audit_id DESC LIMIT 1", (str(doc_id),))                # this run's Done
    assert [w["changed_by"] for w in who] == [str(lawyer.user_id)]
    # the reclaim (admin) kept the requester; the re-run did not change it either
    assert admin_sql("SELECT analysis_requested_by AS u FROM document WHERE doc_id = %s",
                     (doc_id,))[0]["u"] == lawyer.user_id


def test_reclaimed_run_of_a_disabled_requester_falls_back_to_nlp_run_as(conn, admin_sql, inline):
    doc_id, lawyer = _doc_and_its_lead(conn, admin_sql)
    admin = user_for(conn, creds("admin")["username"])
    _make_processing(conn, lawyer, doc_id, get_settings().nlp_stale_minutes + 1, admin=admin)
    admin_sql("SELECT admin_set_user_active(%s, false)", (lawyer.user_id,))

    assert analysis.sweep_stale() == [doc_id]
    assert inline.submitted == [("_analyse", (analysis.run_as_admin(), doc_id))]
    assert _status(admin_sql, doc_id) == "Done"


def test_late_save_of_a_reclaimed_run_is_rejected(conn, admin_sql, monkeypatch):
    """Worker A starts, stalls past NLP_STALE_MINUTES and is reclaimed; worker B starts a new run.
    A's late save / fail must be refused, and B's run must be untouched."""
    doc_id, lawyer = _doc_and_its_lead(conn, admin_sql)
    admin = user_for(conn, creds("admin")["username"])
    before = admin_sql("SELECT count(*) AS n FROM nlp_analysis WHERE doc_id = %s", (doc_id,))[0]["n"]
    claim_a = _make_processing(conn, lawyer, doc_id, 6, admin=admin)
    reclaim_stale(conn, _ctx(admin), 5)
    with conn.transaction():
        deps.set_context(conn, lawyer)
        claim_b = conn.execute("SELECT start_document_analysis(%s) AS c", (doc_id,)).fetchone()["c"]
    assert claim_b is not None and claim_b != claim_a

    for sql, args in [("SELECT save_nlp_analysis(%s, %s, 'late', %s)", (doc_id, claim_a, Jsonb(RESULT))),
                      ("SELECT fail_document_analysis(%s, %s, 'late')", (doc_id, claim_a)),
                      ("SELECT save_nlp_analysis(%s, NULL, 'no claim', %s)", (doc_id, Jsonb(RESULT)))]:
        with pytest.raises(pgerr.RaiseException, match="no longer current") as e:
            with conn.transaction():
                deps.set_context(conn, lawyer)
                conn.execute(sql, args)
        assert e.value.diag.sqlstate == "P0001" and "reclaimed or re-queued" in e.value.diag.message_hint

    st = admin_sql("SELECT analysis_status::text AS s, analysis_claim AS c FROM document WHERE doc_id = %s", (doc_id,))[0]
    assert (st["s"], st["c"]) == ("Processing", claim_b)                            # B's run is intact
    with conn.transaction():
        deps.set_context(conn, lawyer)
        conn.execute("SELECT save_nlp_analysis(%s, %s, 'test', %s)", (doc_id, claim_b, Jsonb(RESULT)))
    assert _status(admin_sql, doc_id) == "Done"
    assert admin_sql("SELECT count(*) AS n FROM nlp_analysis WHERE doc_id = %s", (doc_id,))[0]["n"] == before + 1


def test_worker_discards_its_result_when_reclaimed_mid_run(conn, admin_sql, monkeypatch):
    """The same race through run_document(): the run is reclaimed while the extractor is busy."""
    doc_id, lawyer = _doc_and_its_lead(conn, admin_sql)
    admin = user_for(conn, creds("admin")["username"])
    before = admin_sql("SELECT count(*) AS n FROM nlp_analysis WHERE doc_id = %s", (doc_id,))[0]["n"]
    with conn.transaction():
        deps.set_context(conn, lawyer)
        conn.execute("SELECT request_reanalysis(%s)", (doc_id,))

    def slow_analyse(*_a, **_k):                     # meanwhile: the run goes stale and is reclaimed
        _age(conn, admin, doc_id, 6)
        assert [r["doc_id"] for r in reclaim_stale(conn, _ctx(admin), 5)] == [doc_id]
        return RESULT

    monkeypatch.setattr(nlp.jobs, "analyse", slow_analyse)
    assert run_document(conn, _ctx(lawyer), doc_id) == "discarded"
    assert _status(admin_sql, doc_id) == "Pending"                                  # left for the next run
    assert admin_sql("SELECT count(*) AS n FROM nlp_analysis WHERE doc_id = %s", (doc_id,))[0]["n"] == before


def test_claim_and_requester_cannot_be_set_directly(conn, admin_sql):
    doc_id, lawyer = _doc_and_its_lead(conn, admin_sql)
    for col, val in [("analysis_claim", "gen_random_uuid()"), ("analysis_requested_by", str(lawyer.user_id))]:
        with pytest.raises(pgerr.RaiseException, match="cannot be set directly"):
            with conn.transaction():
                deps.set_context(conn, lawyer)
                conn.execute(f"UPDATE document SET {col} = {val} WHERE doc_id = %s", (doc_id,))


def test_party_role_must_be_a_party_role(conn, admin_sql):
    admin = user_for(conn, creds("admin")["username"])
    doc_id = admin_sql("SELECT doc_id FROM document ORDER BY doc_id LIMIT 1")[0]["doc_id"]
    claim = _make_processing(conn, admin, doc_id, minutes_ago=0)
    result = {"parties": [{"name": "A B", "kind": "PERSON", "role": "Landlord", "role_label": "Landlord"}],
              "dates": [], "sections": [], "citations": [], "clauses": [], "deadlines": []}
    with pytest.raises(pgerr.RaiseException, match="Invalid party role"):
        with conn.transaction():
            deps.set_context(conn, admin)
            conn.execute("SELECT save_nlp_analysis(%s, %s, 'test', %s)", (doc_id, claim, Jsonb(result)))
    result["parties"][0]["role"] = None                  # contract roles: role null, label kept
    with conn.transaction():
        deps.set_context(conn, admin)
        conn.execute("SELECT save_nlp_analysis(%s, %s, 'test', %s)", (doc_id, claim, Jsonb(result)))
    assert _status(admin_sql, doc_id) == "Done"


def test_startup_warm_up_loads_spacy_and_the_embedding_model(monkeypatch):
    """Both models load at API startup, so the first semantic search does not pay the model load (~10 s).
    A failing embedding load is logged and does not stop the spaCy warm-up."""
    import nlp.embeddings
    import nlp.extract
    calls = []
    monkeypatch.setattr(nlp.extract, "load_model", lambda: calls.append("spacy"))
    monkeypatch.setattr(nlp.embeddings, "embed", lambda text: calls.append("embed") or [0.0] * 384)
    analysis._warm_up()
    assert calls == ["spacy", "embed"]

    def broken(_text):
        raise OSError("no model in the cache and no network")
    calls.clear()
    monkeypatch.setattr(nlp.embeddings, "embed", broken)
    analysis._warm_up()                           # must not raise
    assert calls == ["spacy"]
