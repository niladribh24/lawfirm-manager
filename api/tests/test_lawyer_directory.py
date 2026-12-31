from .conftest import assert_error


def test_directory_and_case_views_agree(client, admin, admin_sql):
    directory = client.get("/lawyers/directory", headers=admin, params={"size": 100})
    assert directory.status_code == 200, directory.text
    profile_count = admin_sql("SELECT count(*) AS n FROM lawyer")[0]["n"]
    assert directory.json()["total"] == profile_count
    lawyer = next(row for row in directory.json()["items"] if row["successes"] and row["current_cases"])
    lawyer_id = lawyer["lawyer_id"]
    search = client.get("/lawyers/directory", headers=admin, params={"q": lawyer["bar_id"]})
    assert search.json()["items"] == [lawyer]

    path = f"/lawyers/{lawyer_id}/cases"
    result = client.get(path, headers=admin, params={"size": 100})
    assert result.status_code == 200, result.text
    summary, cases = result.json()["lawyer"], result.json()["cases"]
    assert summary == lawyer
    expected = admin_sql("""
        SELECT a.case_id, a.role AS assignment_role, c.status
        FROM case_assignment a JOIN legal_case c USING (case_id)
        WHERE a.lawyer_id = %s
    """, (lawyer_id,))
    assert cases["total"] == len(expected) == lawyer["total_cases"]
    assert {c["case_id"]: (c["assignment_role"], c["status"]) for c in cases["items"]} == {
        c["case_id"]: (c["assignment_role"], c["status"]) for c in expected
    }
    current = client.get(path, headers=admin, params={"current_only": "true", "size": 100}).json()["cases"]
    assert current["total"] == lawyer["current_cases"]
    assert current["items"] == [c for c in cases["items"] if c["status"] != "Closed"]
    successes = 0
    for case in cases["items"]:
        final_outcome = None
        if case["status"] == "Closed":
            hearings = client.get(f"/cases/{case['case_id']}/hearings", headers=admin).json()
            final_outcome = next((h["outcome"] for h in reversed(hearings)
                                  if h["outcome"] in {"Decreed", "Acquitted", "Dismissed", "Convicted", "Disposed"}), None)
        assert case["final_outcome"] == final_outcome
        successes += final_outcome in {"Decreed", "Acquitted"}
    assert lawyer["successes"] == successes
    assert_error(client.get("/lawyers/2147483647/cases", headers=admin), 404, "api", "not_found")


def test_disabling_lawyer_updates_active_count_but_keeps_profile(client, admin, busy_lawyer):
    lawyer, _ = busy_lawyer
    dashboard = "/reports/dashboard"
    detail = f"/lawyers/{lawyer.lawyer_id}/cases"
    active_before = client.get(dashboard, headers=admin).json()["totals"]["active_lawyers"]
    before = client.get(detail, headers=admin).json()["lawyer"]
    assert before["is_active"] is True

    response = client.patch(f"/users/{lawyer.user_id}/active", headers=admin, json={"is_active": False})
    assert response.status_code == 200, response.text
    assert client.get(dashboard, headers=admin).json()["totals"]["active_lawyers"] == active_before - 1
    assert client.get(detail, headers=admin).json()["lawyer"] == {**before, "is_active": False}


def test_lawyer_directory_is_admin_only(client, busy_lawyer, client_user):
    lawyer, headers = busy_lawyer
    for caller in (headers, client_user[1]):
        assert_error(client.get("/lawyers/directory", headers=caller), 403, "api", "forbidden")
        assert_error(client.get(f"/lawyers/{lawyer.lawyer_id}/cases", headers=caller), 403, "api", "forbidden")
        dashboard = client.get("/reports/dashboard", headers=caller)
        assert dashboard.status_code == 200, dashboard.text
        assert "active_lawyers" not in dashboard.json()["totals"]
