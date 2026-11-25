"""Sign-up and admin account management."""
from app.security import register_limiter

from .conftest import assert_error, creds

GOOD_PW = "Str0ng!Passw0rd"


def signup_body(**over) -> dict:
    body = {"client_type": "Individual", "fname": "Neha", "lname": "Kulkarni", "email": "neha.kulkarni@example.com",
            "phone": "+919845098765", "street": "No. 8, 3rd Cross, Basavanagudi", "city": "Bengaluru",
            "pincode": "560004", "username": "neha.kulkarni", "password": GOOD_PW, "password_confirm": GOOD_PW}
    body.update(over)
    return body


def bearer_from(resp) -> dict:
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_register_creates_a_client_and_logs_in(client, admin):
    r = client.post("/auth/register", json=signup_body())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["role"] == "client" and body["client_id"] and body["lawyer_id"] is None
    assert "password" not in r.text and "$2b$" not in r.text
    h = bearer_from(r)
    me = client.get("/auth/me", headers=h).json()
    assert me["username"] == "neha.kulkarni" and me["profile"]["name"] == "Neha Kulkarni"
    # a brand-new client sees no cases and only their own client row
    assert client.get("/cases", headers=h).json()["total"] == 0
    assert client.get("/clients", headers=h).json()["total"] == 1
    # the password works for a normal login too, and the sign-up is in the audit log
    assert client.post("/auth/login", data={"username": "neha.kulkarni", "password": GOOD_PW}).status_code == 200
    audit = client.get("/audit?table=app_user&size=1", headers=admin).json()["items"][0]
    assert audit["operation"] == "INSERT" and audit["changed_by"] == "self-signup"
    assert audit["new_data"]["password_hash"] == "[redacted]"


def test_register_corporate_client(client):
    r = client.post("/auth/register", json=signup_body(client_type="Corporate", fname="Malnad Spices LLP", lname=None,
                                                       email="accounts@malnadspices.example", username="malnad.spices"))
    assert r.status_code == 201, r.text


def test_weak_password_is_rejected_by_the_api(client):
    err = assert_error(client.post("/auth/register", json=signup_body(password="password1", password_confirm="password1")),
                       422, "api", "validation_error")
    assert err["field"] == "password" and "upper-case" in err["message"]
    err = assert_error(client.post("/auth/register", json=signup_body(password_confirm="Different!Pass1")), 422, "api")
    assert "do not match" in err["message"]


def test_register_rejects_role_escalation_fields(client):
    err = assert_error(client.post("/auth/register", json=signup_body(role="admin")), 422, "api")
    assert err["field"] == "role"                     # extra='forbid': sign-up can never pick a role


def test_duplicate_email_and_username_are_409_from_the_database(client):
    assert client.post("/auth/register", json=signup_body()).status_code == 201
    err = assert_error(client.post("/auth/register", json=signup_body(username="someone.else")), 409, "database",
                       "unique_violation")
    assert err["field"] == "email" and "already exists" in err["message"]
    err = assert_error(client.post("/auth/register", json=signup_body(email="other@example.com")), 409, "database")
    assert err["field"] == "username" and "already taken" in err["message"]


def test_register_rate_limit(client):
    register_limiter.reset()
    for i in range(5):
        client.post("/auth/register", json=signup_body(username=f"user.{i}", email=f"user{i}@example.com"))
    assert_error(client.post("/auth/register", json=signup_body(username="user.9", email="user9@example.com")),
                 429, "api", "too_many_requests")


def test_client_cannot_use_user_admin_endpoints(client, client_user):
    _, h = client_user
    assert_error(client.get("/users", headers=h), 403, "api", "forbidden")
    assert_error(client.post("/users/admins", headers=h,
                             json={"username": "evil.admin", "password": GOOD_PW, "password_confirm": GOOD_PW}), 403, "api")
    assert_error(client.patch("/users/1/active", headers=h, json={"is_active": False}), 403, "api")


def test_admin_creates_lawyer_who_can_log_in(client, admin):
    body = {"username": "adv.new.lawyer", "password": GOOD_PW, "password_confirm": GOOD_PW, "bar_id": "KAR/4321/2020",
            "fname": "Ritu", "lname": "Hegde", "email": "ritu.hegde@legalcms.example", "phone": "+919900887766",
            "enrollment_date": "2020-06-15", "hourly_rate": "2500.00", "supervisor_id": 1,
            "specializations": ["Civil", "Property"]}
    r = client.post("/users/lawyers", headers=admin, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["role"] == "lawyer" and r.json()["is_active"] is True
    tok = client.post("/auth/login", data={"username": "adv.new.lawyer", "password": GOOD_PW})
    assert tok.status_code == 200 and tok.json()["role"] == "lawyer"
    assert client.get("/cases", headers=bearer_from(tok)).json()["total"] == 0
    # bar id year must match the enrollment year (API), and the DB re-checks the supervisor rule
    assert_error(client.post("/users/lawyers", headers=admin, json={**body, "username": "x.y.z", "bar_id": "KAR/4322/2019"}),
                 422, "api")


def test_inactive_user_cannot_log_in_and_token_stops_working(client, admin, conn):
    from .conftest import user_for
    lw = creds("lawyer")
    tok = client.post("/auth/login", data=lw)
    assert tok.status_code == 200
    uid = user_for(conn, lw["username"]).user_id
    r = client.patch(f"/users/{uid}/active", headers=admin, json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert_error(client.post("/auth/login", data=lw), 403, "api", contains="disabled")
    assert_error(client.get("/cases", headers=bearer_from(tok)), 401, "api")       # existing token is dead too
    assert client.patch(f"/users/{uid}/active", headers=admin, json={"is_active": True}).status_code == 200
    assert client.post("/auth/login", data=lw).status_code == 200


def test_admin_cannot_disable_self_and_can_reset_passwords(client, admin, conn):
    from .conftest import user_for
    me = user_for(conn, creds("admin")["username"]).user_id
    assert_error(client.patch(f"/users/{me}/active", headers=admin, json={"is_active": False}), 422, "database",
                 contains="your own account")
    cl = creds("client")
    uid = user_for(conn, cl["username"]).user_id
    r = client.post(f"/users/{uid}/password", headers=admin, json={"password": GOOD_PW, "password_confirm": GOOD_PW})
    assert r.status_code == 200
    assert client.post("/auth/login", data=cl).status_code == 401
    assert client.post("/auth/login", data={"username": cl["username"], "password": GOOD_PW}).status_code == 200
    users = client.get("/users?role=lawyer&size=100", headers=admin).json()
    assert users["total"] == 18 and all("password_hash" not in u for u in users["items"])
