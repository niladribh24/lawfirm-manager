from .conftest import assert_error


def test_courts_with_judges(client, busy_lawyer):
    _, h = busy_lawyer
    courts = client.get("/courts", headers=h).json()
    assert len(courts) == 8 and all(len(c["judges"]) == 2 for c in courts)


def test_audit_log_is_admin_only_and_records_changes(client, admin, busy_lawyer, client_user):
    assert_error(client.get("/audit", headers=busy_lawyer[1]), 403, "api")
    assert_error(client.get("/audit", headers=client_user[1]), 403, "api")
    case_id = client.get("/cases?status=Open&size=1", headers=admin).json()["items"][0]["case_id"]
    assert client.patch(f"/cases/{case_id}", json={"priority": "Urgent"}, headers=admin).status_code == 200
    rows = client.get("/audit?table=legal_case&size=5", headers=admin).json()["items"]
    top = rows[0]
    assert top["operation"] == "UPDATE" and top["row_pk"] == {"case_id": case_id}
    assert top["new_data"]["priority"] == "Urgent" and top["changed_by_role"] == "admin"


def test_dashboard_totals(client, admin, client_user):
    t = client.get("/reports/dashboard", headers=admin).json()["totals"]
    assert t["open_cases"] == 70 and t["hearings_next_7_days"] == 7 and t["overdue_invoices"] > 0
    c = client.get("/reports/dashboard", headers=client_user[1]).json()["totals"]
    assert c["open_cases"] < t["open_cases"] and float(c["billed"]) < float(t["billed"])
