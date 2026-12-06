"""Test harness.

Every test gets ONE connection as app_api (never the owner) inside a transaction that is always
rolled back (force_rollback). get_db / get_anon_db are overridden so each HTTP request runs in a
SAVEPOINT on that connection, starting - exactly like production - with set_app_context().
The seeded database is therefore never modified by the tests.
"""
from __future__ import annotations

import csv
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app import analysis, deps
from app.config import PROJECT_ROOT, get_settings
from app.main import app
from app.security import TokenUser, create_access_token, lockout, register_limiter

USERS = list(csv.DictReader(open(PROJECT_ROOT / "data" / "users_plaintext.csv", encoding="utf-8")))
APP_USERS = list(csv.DictReader(open(PROJECT_ROOT / "data" / "csv" / "app_user.csv", encoding="utf-8")))


def creds(role: str, index: int = 0) -> dict:
    u = [x for x in USERS if x["role"] == role][index]
    return {"username": u["username"], "password": u["password"]}


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    c = psycopg.connect(get_settings().conninfo, autocommit=True, row_factory=dict_row)
    assert c.execute("SELECT current_user AS u").fetchone()["u"] == "app_api"
    outer = c.transaction(force_rollback=True)
    outer.__enter__()
    try:
        yield c
    finally:
        outer.__exit__(None, None, None)
        c.close()


@pytest.fixture
def client(conn) -> Iterator[TestClient]:
    def _db(user: TokenUser = Depends(deps.get_current_user)):
        with conn.transaction():                      # savepoint per request
            deps.set_context(conn, user)
            yield conn

    def _anon():
        with conn.transaction():
            yield conn

    app.dependency_overrides[deps.get_db] = _db
    app.dependency_overrides[deps.get_anon_db] = _anon
    # uploads would start a background analysis on a SEPARATE pooled connection, which cannot see
    # this test's uncommitted rows; analysis is tested directly instead (test_nlp_*.py)
    get_settings().nlp_on_upload = False
    lockout.reset()
    register_limiter.reset()
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()
    lockout.reset()


def user_for(conn, username: str) -> TokenUser:
    r = conn.execute("SELECT * FROM api_auth_lookup(%s)", (username,)).fetchone()
    return TokenUser(user_id=r["user_id"], username=r["username"], role=r["role"],
                     lawyer_id=r["lawyer_id"], client_id=r["client_id"])


def bearer(user: TokenUser) -> dict:
    return {"Authorization": f"Bearer {create_access_token(user)}"}


def username_of_lawyer(lawyer_id: int) -> str:
    return next(u["username"] for u in APP_USERS if u["lawyer_id"] == str(lawyer_id))


@pytest.fixture
def admin(conn) -> dict:
    return bearer(user_for(conn, creds("admin")["username"]))


@pytest.fixture
def admin_sql(conn):
    """Run a read-only lookup query with an admin context (inside its own savepoint)."""
    admin_user = user_for(conn, creds("admin")["username"])

    def run(sql: str, params=None) -> list[dict]:
        with conn.transaction():
            deps.set_context(conn, admin_user)
            return conn.execute(sql, params).fetchall()
    return run


@pytest.fixture
def busy_lawyer(conn, admin_sql) -> tuple[TokenUser, dict]:
    """The lawyer with the most cases, plus auth headers."""
    lid = admin_sql("SELECT lawyer_id FROM case_assignment GROUP BY lawyer_id ORDER BY count(*) DESC, lawyer_id LIMIT 1")[0]["lawyer_id"]
    u = user_for(conn, username_of_lawyer(lid))
    return u, bearer(u)


@pytest.fixture
def client_user(conn, admin_sql) -> tuple[TokenUser, dict]:
    """A client that has an invoice with an outstanding balance."""
    cid = admin_sql("SELECT client_id FROM invoice WHERE status <> 'Paid' ORDER BY invoice_id LIMIT 1")[0]["client_id"]
    uname = next(u["username"] for u in APP_USERS if u["client_id"] == str(cid))
    u = user_for(conn, uname)
    return u, bearer(u)


def lead_headers(conn, admin_sql, case_id: int) -> dict:
    lid = admin_sql("SELECT lawyer_id FROM case_assignment WHERE case_id = %s AND role = 'Lead'", (case_id,))[0]["lawyer_id"]
    return bearer(user_for(conn, username_of_lawyer(lid)))


def assert_error(resp, status: int, source: str, code: str | None = None, contains: str | None = None) -> dict:
    assert resp.status_code == status, resp.text
    err = resp.json()["error"]
    assert err["source"] == source, err
    if code:
        assert err["code"] == code, err
    if contains:
        assert contains.lower() in err["message"].lower(), err
    return err


# ---- NLP worker stand-in -------------------------------------------------------------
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
    """Analysis jobs run synchronously on the test's connection (instead of the pool + threads)."""
    pool = _InlinePool(conn)
    monkeypatch.setattr(analysis, "get_pool", lambda: pool)
    monkeypatch.setattr(analysis, "_pool", lambda: pool)
    monkeypatch.setattr(analysis.time, "sleep", lambda _s: None)
    monkeypatch.setattr(get_settings(), "nlp_on_upload", True)
    return pool
