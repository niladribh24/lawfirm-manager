"""Shared helpers for the integration / stress scripts in scripts/stress/.

They talk to a RUNNING API (default http://127.0.0.1:8000) and read the database as the owner only to
pick test subjects and to verify results. Credentials come from data/users_plaintext.csv and .env, the
same files the test-suite uses; nothing is printed except usernames.

These scripts WRITE to the database (uploads, re-analyses, failed logins). Run `make reset && make seed-full`
afterwards to get back to the demo state.
"""
from __future__ import annotations

import csv
import os
import statistics
import sys
import time
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
BASE = os.environ.get("API_BASE", "http://127.0.0.1:8000")
USERS = {r["username"]: r for r in csv.DictReader(open(ROOT / "data" / "users_plaintext.csv", encoding="utf-8"))}


def _env() -> dict:
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def owner_conn() -> psycopg.Connection:
    e = _env()
    return psycopg.connect(host=e.get("DB_HOST", "localhost"), port=int(e.get("DB_PORT", 5433)),
                           dbname=e.get("POSTGRES_DB", "legal_cms"), user=e.get("POSTGRES_USER", "postgres"),
                           password=e.get("POSTGRES_PASSWORD"), autocommit=True, row_factory=dict_row)


def q(sql: str, params=None) -> list[dict]:
    with owner_conn() as c:
        return c.execute(sql, params).fetchall()


def username_for(*, lawyer_id: int | None = None, client_id: int | None = None) -> str:
    col, val = ("lawyer_id", lawyer_id) if lawyer_id is not None else ("client_id", client_id)
    return q(f"SELECT username FROM app_user WHERE {col} = %s", (val,))[0]["username"]


def admin_username() -> str:
    return next(u for u, r in USERS.items() if r["role"] == "admin")


_tokens: dict[str, str] = {}


def token(username: str, http: httpx.Client | None = None) -> str:
    if username not in _tokens:
        c = http or httpx.Client(base_url=BASE, timeout=30)
        r = c.post("/auth/login", data={"username": username, "password": USERS[username]["password"]})
        r.raise_for_status()
        _tokens[username] = r.json()["access_token"]
    return _tokens[username]


def hdr(username: str) -> dict:
    return {"Authorization": f"Bearer {token(username)}"}


def client(**kw) -> httpx.Client:
    return httpx.Client(base_url=BASE, timeout=kw.pop("timeout", 60), **kw)


class Results:
    """Collects PASS/FAIL lines and prints a summary; exit code 1 if anything failed."""

    def __init__(self, title: str):
        self.title, self.rows = title, []
        print(f"== {title}")

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append((name, ok, detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  -- {detail}" if detail and not ok else ""))
        return ok

    def done(self) -> int:
        failed = [r for r in self.rows if not r[1]]
        print(f"== {self.title}: {len(self.rows) - len(failed)} passed, {len(failed)} failed")
        return 1 if failed else 0


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    k = max(0, min(len(s) - 1, round(p / 100 * (len(s) - 1))))
    return s[k]


def summary(values: list[float]) -> str:
    if not values:
        return "n=0"
    return (f"n={len(values)} p50={pct(values, 50)*1000:.0f}ms p95={pct(values, 95)*1000:.0f}ms "
            f"max={max(values)*1000:.0f}ms mean={statistics.mean(values)*1000:.0f}ms")


def wait_api(timeout: float = 60) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if httpx.get(BASE + "/health", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    sys.exit(f"API not reachable at {BASE}")
