"""B3: upload (201) and re-analyse (202) must COMMIT before the response is sent and before the
background job is scheduled.

These tests use the REAL get_db (no savepoint override), so they commit to the database: one test
document is uploaded and deleted again (its audit_log rows stay, like any other change). The background
job is replaced by a probe that looks at the document from a SEPARATE connection, which is exactly what
the NLP worker does: anything it cannot see there was not committed yet.
"""
from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app import db as app_db
from app import deps
from app.config import get_settings
from app.main import app
from app.routers import documents as documents_router
from app.routers import insights as insights_router

from .conftest import bearer, creds, user_for, username_of_lawyer


def _committed_status(user, doc_id: int) -> str | None:
    """analysis_status of doc_id as `user` sees it from a new connection (None = not visible)."""
    with psycopg.connect(get_settings().conninfo, autocommit=True, row_factory=dict_row) as c:
        with c.transaction():
            deps.set_context(c, user)
            row = c.execute("SELECT analysis_status::text AS s FROM document WHERE doc_id = %s", (doc_id,)).fetchone()
    return row["s"] if row else None


@pytest.fixture
def real_db_client(conn):
    """TestClient with the production get_db (no lifespan: no worker pool, no model loading)."""
    saved = dict(app.dependency_overrides)
    app.dependency_overrides.clear()
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.update(saved)
        app_db.close_pool()
        app_db._pool = None


def test_upload_and_reanalyse_commit_before_the_job_is_scheduled(real_db_client, conn, admin_sql, monkeypatch):
    case_id = 26
    lid = admin_sql("SELECT lawyer_id FROM case_assignment WHERE case_id = %s AND role = 'Lead'", (case_id,))[0]["lawyer_id"]
    lawyer = user_for(conn, username_of_lawyer(lid))
    admin = user_for(conn, creds("admin")["username"])
    seen: list[tuple[str, int, str | None]] = []

    def probe(kind):
        return lambda user, doc_id: seen.append((kind, doc_id, _committed_status(user, doc_id)))

    monkeypatch.setattr(documents_router, "analyse_in_background", probe("upload"))
    monkeypatch.setattr(insights_router, "analyse_in_background", probe("reanalyse"))

    doc_id = None
    try:
        r = real_db_client.post(f"/cases/{case_id}/documents", headers=bearer(lawyer), data={"doc_type": "Legal Notice"},
                                files={"file": ("b3_commit_probe.txt", b"LEGAL NOTICE. Pay within 15 days.", "text/plain")})
        assert r.status_code == 201, r.text
        doc_id = r.json()["doc_id"]
        assert seen == [("upload", doc_id, "Pending")], "the upload was not committed when its job was scheduled"

        # Pending -> Failed as admin (committed), so that re-analysis is allowed
        with psycopg.connect(get_settings().conninfo, autocommit=True, row_factory=dict_row) as c:
            with c.transaction():
                deps.set_context(c, admin)
                claim = c.execute("SELECT start_document_analysis(%s) AS c", (doc_id,)).fetchone()["c"]
                c.execute("SELECT fail_document_analysis(%s, %s, 'B3 test')", (doc_id, claim))

        r = real_db_client.post(f"/documents/{doc_id}/reanalyze", headers=bearer(lawyer))
        assert r.status_code == 202, r.text
        assert seen[-1] == ("reanalyse", doc_id, "Pending"), "Failed -> Pending was not committed when the job was scheduled"
    finally:
        if doc_id is not None:
            with psycopg.connect(get_settings().conninfo, autocommit=True, row_factory=dict_row) as c:
                with c.transaction():
                    deps.set_context(c, admin)
                    c.execute("DELETE FROM document WHERE doc_id = %s", (doc_id,))
