"""Choosing a lawyer for a case: GET /cases/{id}/lawyer-candidates and v_lawyer_win_record."""
from __future__ import annotations

import pytest

from .conftest import assert_error

# Worked out by hand from the seed: every closed case with a winner, True = our client won.
# 91 is a criminal petition (Bhavya Bath vs State): the Accused brought it, so Dismissed is a loss.
SEED_RESULTS = {
    2: False, 11: True, 12: False, 20: False, 28: False, 32: True, 39: True, 41: True, 46: False, 51: False,
    57: False, 63: True, 69: True, 73: True, 77: False, 80: False, 89: False, 90: True, 91: False, 95: True,
    97: True, 98: True, 100: True,
}


@pytest.mark.parametrize("case_type", ["Civil", "Criminal", "Property", "Family"])
def test_only_unassigned_specialists_are_offered(client, admin, admin_sql, case_type):
    case_id = admin_sql("SELECT case_id FROM legal_case WHERE case_type = %s::case_type AND status <> 'Closed' "
                        "ORDER BY case_id LIMIT 1", (case_type,))[0]["case_id"]
    expected = {r["lawyer_id"] for r in admin_sql(
        "SELECT lawyer_id FROM lawyer_specialization WHERE specialization::text = %s "
        "EXCEPT SELECT lawyer_id FROM case_assignment WHERE case_id = %s", (case_type, case_id))}
    r = client.get(f"/cases/{case_id}/lawyer-candidates", headers=admin)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert expected and {x["lawyer_id"] for x in rows} == expected and len(rows) == len(expected)
    assert all(case_type in x["specializations"] for x in rows)
    assert [x["active_cases"] for x in rows] == sorted(x["active_cases"] for x in rows)
    for x in rows:
        active = admin_sql("SELECT count(*) AS n FROM case_assignment JOIN legal_case USING (case_id) "
                           "WHERE lawyer_id = %s AND status <> 'Closed'", (x["lawyer_id"],))[0]["n"]
        assert x["active_cases"] == active


def test_win_record_matches_the_seed(admin_sql):
    team: dict[int, list[bool]] = {}
    for a in admin_sql("SELECT case_id, lawyer_id FROM case_assignment"):
        if a["case_id"] in SEED_RESULTS:
            team.setdefault(a["lawyer_id"], []).append(SEED_RESULTS[a["case_id"]])
    rows = admin_sql("SELECT * FROM v_lawyer_win_record")
    assert len(rows) == admin_sql("SELECT count(*) AS n FROM lawyer")[0]["n"]
    for r in rows:
        results = team.get(r["lawyer_id"], [])
        assert (r["decided_cases"], r["won_cases"]) == (len(results), sum(results)), r
        if results:
            assert abs(r["win_rate_pct"] - 100 * sum(results) / len(results)) <= 0.5
        else:
            assert r["win_rate_pct"] is None


def test_candidates_are_admin_only(client, admin, busy_lawyer, client_user):
    for headers in (busy_lawyer[1], client_user[1]):
        assert_error(client.get("/cases/4/lawyer-candidates", headers=headers), 403, "api")
    assert_error(client.get("/cases/999999/lawyer-candidates", headers=admin), 404, "api")
