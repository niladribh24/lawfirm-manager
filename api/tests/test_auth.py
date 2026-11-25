from app.security import TokenUser, create_access_token

from .conftest import assert_error, bearer, creds


def test_login_success_returns_jwt_and_me(client):
    r = client.post("/auth/login", data=creds("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token_type"] == "bearer" and body["role"] == "admin" and body["expires_in"] == 3600
    assert "password" not in r.text and "$2b$" not in r.text
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200 and me.json()["role"] == "admin"
    assert "password_hash" not in me.text


def test_login_lawyer_and_client_profiles(client):
    for role in ("lawyer", "client"):
        tok = client.post("/auth/login", data=creds(role)).json()["access_token"]
        me = client.get("/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
        assert me["role"] == role and me["profile"] is not None


def test_login_failure_is_generic(client):
    wrong_pw = client.post("/auth/login", data={**creds("admin"), "password": "wrong-password"})
    no_user = client.post("/auth/login", data={"username": "nobody.here", "password": "whatever"})
    e1 = assert_error(wrong_pw, 401, "api", "unauthorized")
    e2 = assert_error(no_user, 401, "api", "unauthorized")
    assert e1["message"] == e2["message"] == "Invalid credentials"       # no user enumeration


def test_lockout_after_five_failures(client):
    good = creds("lawyer")
    for _ in range(5):
        assert client.post("/auth/login", data={**good, "password": "bad"}).status_code == 401
    locked = client.post("/auth/login", data=good)                       # even the right password
    assert_error(locked, 429, "api", "too_many_requests")
    assert int(locked.headers["Retry-After"]) > 14 * 60
    # unknown usernames lock the same way, so the lock reveals nothing
    for _ in range(5):
        client.post("/auth/login", data={"username": "ghost", "password": "x"})
    assert client.post("/auth/login", data={"username": "ghost", "password": "x"}).status_code == 429
    # other accounts are unaffected
    assert client.post("/auth/login", data=creds("admin")).status_code == 200


def test_missing_and_malformed_token(client):
    assert_error(client.get("/cases"), 401, "api", "unauthorized", "not authenticated")
    assert_error(client.get("/cases", headers={"Authorization": "Bearer not.a.jwt"}), 401, "api", "unauthorized")


def test_expired_token(client, conn):
    from .conftest import user_for
    u = user_for(conn, creds("admin")["username"])
    expired = create_access_token(u, expires_minutes=-1)
    assert_error(client.get("/cases", headers={"Authorization": f"Bearer {expired}"}), 401, "api", contains="expired")


def test_token_for_unknown_user_is_rejected_by_the_database(client):
    forged = TokenUser(user_id=999999, username="ghost", role="admin", lawyer_id=None, client_id=None)
    assert_error(client.get("/cases", headers=bearer(forged)), 401, "api")


def test_token_with_wrong_role_ids_is_rejected(client, conn):
    from .conftest import user_for
    real = user_for(conn, creds("client")["username"])
    escalated = TokenUser(real.user_id, real.username, "admin", None, None)   # claims admin
    assert_error(client.get("/cases", headers=bearer(escalated)), 401, "api")
