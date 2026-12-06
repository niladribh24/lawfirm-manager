"""Phase 2: insight / deadline endpoints and their RLS scoping, and the re-analyse permission check.

Requires the seeded database to be analysed (`make seed-full`); the analyses themselves are
read-only here, any new ones are written inside the rolled-back test transaction.
"""
from __future__ import annotations

import pytest

from app import deps

from .conftest import APP_USERS, assert_error, bearer, creds, user_for, username_of_lawyer


def _client_user(conn, client_id):
    return user_for(conn, next(u["username"] for u in APP_USERS if u["client_id"] == str(client_id)))


@pytest.fixture
def two_clients(conn, admin_sql):
    """(client A, A's analysed doc + case) and (client B's analysed doc + case), A != B, both with logins."""
    with_login = {int(u["client_id"]) for u in APP_USERS if u["client_id"]}
    rows = admin_sql("SELECT DISTINCT ON (c.client_id) c.client_id, c.case_id, d.doc_id FROM document d "
                     "JOIN legal_case c USING (case_id) JOIN nlp_analysis n USING (doc_id) "
                     "ORDER BY c.client_id, d.doc_id")
    rows = [r for r in rows if r["client_id"] in with_login][:2]
    assert len(rows) == 2, "run `make seed-full` first (documents must be analysed)"
    return _client_user(conn, rows[0]["client_id"]), rows[0], rows[1]


def test_client_cannot_read_another_clients_analysis(client, conn, two_clients):
    a_user, own, other = two_clients
    h = bearer(a_user)
    # own: visible
    r = client.get(f"/documents/{own['doc_id']}/analysis", headers=h)
    assert r.status_code == 200 and r.json()["analysis_no"] >= 1 and r.json()["parties"]
    assert client.get(f"/cases/{own['case_id']}/insights", headers=h).status_code == 200
    # someone else's: indistinguishable from a missing id
    assert_error(client.get(f"/documents/{other['doc_id']}/analysis", headers=h), 404, "api")
    assert_error(client.get(f"/cases/{other['case_id']}/insights", headers=h), 404, "api")
    # and it is the database, not the API, that hides it: plain SELECTs in the client's context
    with conn.transaction():
        deps.set_context(conn, a_user)
        for sql in ("SELECT count(*) AS n FROM nlp_analysis WHERE doc_id = %s",
                    "SELECT count(*) AS n FROM v_case_document_insights WHERE doc_id = %s"):
            assert conn.execute(sql, (other["doc_id"],)).fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM v_upcoming_deadlines WHERE client_id <> %s",
                            (a_user.client_id,)).fetchone()["n"] == 0


def test_case_insights_rollup(client, admin, admin_sql):
    case_id = admin_sql("SELECT case_id FROM document GROUP BY case_id HAVING count(*) >= 2 ORDER BY case_id LIMIT 1")[0]["case_id"]
    body = client.get(f"/cases/{case_id}/insights", headers=admin).json()
    assert body["documents_total"] == len(body["documents"]) >= 2
    assert body["by_status"] == {"Done": body["documents_total"]}
    assert sum(body["predicted_types"].values()) <= body["documents_total"]
    assert len({p["name"].casefold() for p in body["parties"]}) == len(body["parties"])
    assert [d["date"] for d in body["deadlines"]] == sorted(d["date"] for d in body["deadlines"])


# ---- a document with a deadline 3 days after app.today, analysed for real -----------------
NOTICE = (b"LEGAL NOTICE\nTo,\nRavi Kumar, aged about 40 years, residing at Mysuru\n"
          b"Sub: Legal notice on behalf of Kaveri Traders Private Limited\n"
          b"You are called upon to pay the outstanding amount on or before 03.12.2026, failing which "
          b"my client shall file a suit for recovery under the Indian Contract Act, 1872.\n")


@pytest.fixture
def urgent_doc(client, conn, admin_sql, inline):
    row = admin_sql("SELECT c.case_id, c.client_id, a.lawyer_id FROM legal_case c JOIN case_assignment a USING (case_id) "
                    "WHERE c.case_type = 'Civil' AND c.status <> 'Closed' AND a.role = 'Lead' ORDER BY c.case_id LIMIT 1")[0]
    lead = user_for(conn, username_of_lawyer(row["lawyer_id"]))
    r = client.post(f"/cases/{row['case_id']}/documents", headers=bearer(lead), data={"doc_type": "Legal Notice"},
                    files={"file": ("notice.txt", NOTICE, "text/plain")})
    assert r.status_code == 201, r.text
    return {**row, "doc_id": r.json()["doc_id"], "lead": lead}


def test_new_deadline_is_urgent_and_scoped(client, conn, admin, admin_sql, urgent_doc):
    doc_id, case_id = urgent_doc["doc_id"], urgent_doc["case_id"]
    a = client.get(f"/documents/{doc_id}/analysis", headers=admin).json()
    assert a["analysis_status"] == "Done"
    dl = next(d for d in a["deadlines"] if d["date"] == "2026-12-03")
    assert (dl["days_left"], dl["status"], dl["trigger"]) == (3, "urgent", "on or before")

    def urgent_ids(headers):
        r = client.get("/reports/deadlines", params={"status": "urgent", "size": 100}, headers=headers)
        assert r.status_code == 200, r.text
        return {i["doc_id"] for i in r.json()["items"]}

    assert doc_id in urgent_ids(admin)
    assert doc_id in urgent_ids(bearer(urgent_doc["lead"]))
    assert doc_id in urgent_ids(bearer(_client_user(conn, urgent_doc["client_id"])))
    outsider = admin_sql("SELECT lawyer_id FROM lawyer WHERE lawyer_id NOT IN "
                         "(SELECT lawyer_id FROM case_assignment WHERE case_id = %s) ORDER BY lawyer_id LIMIT 1",
                         (case_id,))[0]["lawyer_id"]
    assert doc_id not in urgent_ids(bearer(user_for(conn, username_of_lawyer(outsider))))
    other_client = admin_sql("SELECT client_id FROM legal_case WHERE client_id <> %s ORDER BY client_id LIMIT 1",
                             (urgent_doc["client_id"],))[0]["client_id"]
    with_login = {int(u["client_id"]) for u in APP_USERS if u["client_id"]}
    if other_client in with_login:
        assert doc_id not in urgent_ids(bearer(_client_user(conn, other_client)))
    # the row carries case, client and lead lawyer
    row = next(i for i in client.get("/reports/deadlines", params={"case_id": case_id}, headers=admin).json()["items"]
               if i["doc_id"] == doc_id)
    assert row["client_id"] == urgent_doc["client_id"] and row["lead_lawyer_id"] == urgent_doc["lawyer_id"]


def test_reanalyze_permissions(client, conn, admin, admin_sql, urgent_doc, inline):
    doc_id, case_id = urgent_doc["doc_id"], urgent_doc["case_id"]
    url = f"/documents/{doc_id}/reanalyze"
    # client: role guard
    assert_error(client.post(url, headers=bearer(_client_user(conn, urgent_doc["client_id"]))), 403, "api")
    # lawyer not on the case: the document is invisible to them
    outsider = admin_sql("SELECT lawyer_id FROM lawyer WHERE lawyer_id NOT IN "
                         "(SELECT lawyer_id FROM case_assignment WHERE case_id = %s) ORDER BY lawyer_id LIMIT 1",
                         (case_id,))[0]["lawyer_id"]
    assert_error(client.post(url, headers=bearer(user_for(conn, username_of_lawyer(outsider)))), 404, "api")
    # the case's lead: accepted, analysed again as the lead -> analysis_no 2
    inline.submitted.clear()
    r = client.post(url, headers=bearer(urgent_doc["lead"]))
    assert r.status_code == 202 and r.json()["analysis_status"] == "Pending", r.text
    assert inline.submitted == [("_analyse", (urgent_doc["lead"], doc_id))]
    a = client.get(f"/documents/{doc_id}/analysis", headers=admin).json()
    assert (a["analysis_status"], a["analysis_no"]) == ("Done", 2)
    assert admin_sql("SELECT count(*) AS n FROM nlp_analysis WHERE doc_id = %s", (doc_id,))[0]["n"] == 2


def test_reanalyze_refused_while_processing_except_admin(client, conn, admin, urgent_doc):
    doc_id = urgent_doc["doc_id"]
    admin_user = user_for(conn, creds("admin")["username"])
    with conn.transaction():
        deps.set_context(conn, admin_user)
        conn.execute("SELECT request_reanalysis(%s)", (doc_id,))
        conn.execute("SELECT start_document_analysis(%s)", (doc_id,))
    assert_error(client.post(f"/documents/{doc_id}/reanalyze", headers=bearer(urgent_doc["lead"])),
                 422, "database", contains="being analysed")
    r = client.post(f"/documents/{doc_id}/reanalyze", headers=admin)        # admin may re-queue a stuck run
    assert r.status_code == 202 and r.json()["analysis_status"] == "Pending"
