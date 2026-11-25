"""One psycopg connection pool (as app_api) plus tiny query helpers.

No ORM: routes call the SQL functions from db/02_functions.sql with SELECT, or run
parameterised queries. Every query runs inside the per-request transaction opened by
deps.get_db(), right after set_app_context(); Row-Level Security filters the rows.
"""
from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import get_settings

_pool: ConnectionPool | None = None


def open_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        s = get_settings()
        _pool = ConnectionPool(
            s.conninfo, min_size=s.db_pool_min, max_size=s.db_pool_max, open=False,
            # autocommit: transactions are explicit (conn.transaction()), so set_app_context()
            # and the request's queries are always in the same BEGIN ... COMMIT block
            kwargs={"autocommit": True, "row_factory": dict_row},
            check=ConnectionPool.check_connection, name="legal-cms",
        )
        _pool.open(wait=True, timeout=10)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


def get_pool() -> ConnectionPool:
    return _pool or open_pool()


def fetch_all(conn: Connection, sql: str, params: Any = None) -> list[dict]:
    return conn.execute(sql, params).fetchall()


def fetch_one(conn: Connection, sql: str, params: Any = None) -> dict | None:
    return conn.execute(sql, params).fetchone()


def scalar(conn: Connection, sql: str, params: Any = None) -> Any:
    row = conn.execute(sql, params).fetchone()
    return None if row is None else next(iter(row.values()))


def paged(conn: Connection, sql: str, params: dict, page: int, size: int) -> dict:
    """Wraps a SELECT so it returns one page plus the total row count (count(*) OVER ())."""
    rows = fetch_all(conn, f"SELECT q.*, count(*) OVER () AS _total FROM ({sql}) q "
                           f"LIMIT %(_limit)s OFFSET %(_offset)s",
                     {**params, "_limit": size, "_offset": (page - 1) * size})
    total = rows[0]["_total"] if rows else 0
    if not rows and page > 1:
        total = scalar(conn, f"SELECT count(*) FROM ({sql}) q", params)
    for r in rows:
        r.pop("_total", None)
    return {"items": rows, "page": page, "size": size, "total": total}
