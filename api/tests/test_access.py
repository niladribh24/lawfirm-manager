"""Authorization: API role guards (403) and PostgreSQL Row-Level Security (404 / filtered lists)."""
from .conftest import assert_error


def _all_ids(client, path, headers, key):
    out, page = [], 1
    while True:
        r = client.get(f"{path}?size=100&page={page}", headers=headers).json()
        out += [x[key] for x in r["items"]]
        if len(out) >= r["total"] or not r["items"]:
            return out
        page += 1


def test_client_calling_admin_route_is_403(client, client_user):
    _, h = client_user
    body = {"client_type": "Individual", "fname": "A", "lname": "B", "email": "a.b@example.com",
            "street": "1 Main Road", "city": "Bengaluru", "pincode": "560001", "phones": ["+919812345678"]}
    assert_error(client.post("/clients", json=body, headers=h), 403, "api", "forbidden")
    assert_error(client.post("/cases/1/invoices", json={"period_start": "2026-10-01", "period_end": "2026-10-31"},
                             headers=h), 403, "api")


def test_lawyer_cannot_see_unassigned_case(client, admin, busy_lawyer):
    _, h = busy_lawyer
    mine = set(_all_ids(client, "/cases", h, "case_id"))
    everything = set(_all_ids(client, "/cases", admin, "case_id"))
    assert 0 < len(mine) < len(everything) == 100
    other = min(everything - mine)
    assert_error(client.get(f"/cases/{other}", headers=h), 404, "api", "not_found")   # RLS hides it
    assert_error(client.get(f"/cases/{other}/hearings", headers=h), 404, "api")
    assert_error(client.patch(f"/cases/{other}", json={"priority": "Low"}, headers=h), 404, "api")
    assert client.get(f"/cases/{min(mine)}", headers=h).status_code == 200


def test_client_sees_only_own_invoices(client, admin, client_user):
    u, h = client_user
    mine = client.get("/invoices?size=100", headers=h).json()
    assert mine["total"] >= 1 and all(i["client_id"] == u.client_id for i in mine["items"])
    all_inv = client.get("/invoices?size=100", headers=admin).json()
    assert all_inv["total"] > mine["total"]
    foreign = next(i["invoice_id"] for i in all_inv["items"] if i["client_id"] != u.client_id)
    assert_error(client.get(f"/invoices/{foreign}", headers=h), 404, "api")
    cases = client.get("/cases?size=100", headers=h).json()["items"]
    assert cases and all(c["client_id"] == u.client_id for c in cases)
    assert client.get("/clients", headers=h).json()["total"] == 1


def test_client_never_gets_internal_notes(client, client_user):
    u, h = client_user
    case_id = client.get("/cases", headers=h).json()["items"][0]["case_id"]
    detail = client.get(f"/cases/{case_id}", headers=h).json()
    assert detail["notes"] is None
    assert_error(client.get(f"/cases/{case_id}/notes", headers=h), 403, "api")
    assert_error(client.get(f"/cases/{case_id}/time-entries", headers=h), 403, "api")
    dash = client.get("/reports/dashboard", headers=h).json()
    assert "caseload_per_lawyer" not in dash and "revenue_by_case_type" not in dash


def test_lawyer_cannot_raise_invoice_or_payment(client, busy_lawyer):
    _, h = busy_lawyer
    assert_error(client.post("/invoices/1/payments", json={"amount": "10.00", "mode": "UPI"}, headers=h), 403, "api")


def test_security_headers_and_cors(client):
    r = client.get("/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Referrer-Policy"] == "no-referrer"
    ok = client.options("/cases", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = client.options("/cases", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_no_hashes_anywhere(client, admin):
    for path in ("/auth/me", "/clients?size=5", "/lawyers?size=5", "/cases/1"):
        r = client.get(path, headers=admin)
        assert r.status_code == 200 and "$2b$" not in r.text and "password" not in r.text
