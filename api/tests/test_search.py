from app.routers import search

from .conftest import assert_error


def test_search_returns_ranked_highlighted_snippets(client, admin):
    r = client.get("/search?q=arbitration&limit=5", headers=admin)
    assert r.status_code == 200, r.text
    docs = r.json()["documents"]
    assert docs and all("<mark>" in d["snippet"] for d in docs)
    assert all(d["file_format"] in ("pdf", "docx", "txt") for d in docs)   # for the file-type icon
    ranks = [float(d["rank"]) for d in docs]
    assert ranks == sorted(ranks, reverse=True)


def test_search_websearch_syntax_and_case_titles(client, admin):
    r = client.get('/search', params={"q": '"legal notice" -arbitration'}, headers=admin).json()
    assert r["documents"] and all("arbitration" not in d["snippet"].lower() for d in r["documents"])
    r = client.get("/search", params={"q": "State of Karnataka"}, headers=admin).json()
    assert r["cases"] and all("karnataka" in c["title"].lower() for c in r["cases"])


def test_search_is_rls_filtered(client, client_user):
    u, h = client_user
    r = client.get("/search?q=section&limit=50", headers=h).json()
    my_cases = {c["case_id"] for c in client.get("/cases?size=100", headers=h).json()["items"]}
    assert {d["case_id"] for d in r["documents"]} <= my_cases


def test_search_input_is_parameterised(client, admin):
    r = client.get("/search", params={"q": "'; DROP TABLE legal_case; --"}, headers=admin)
    assert r.status_code == 200
    assert client.get("/cases?size=1", headers=admin).json()["total"] == 100
    r = client.get("/cases", params={"q": "%' OR '1'='1"}, headers=admin)
    assert r.status_code == 200 and r.json()["total"] == 0


def test_search_validation(client, admin):
    assert_error(client.get("/search?q=a", headers=admin), 422, "api")
    assert_error(client.get("/search?q=arbitration&mode=other", headers=admin), 422, "api")


def test_semantic_search_obeys_case_visibility(client, conn, admin, client_user, monkeypatch):
    user, headers = client_user
    vector = [1.0] + [0.0] * 383
    monkeypatch.setattr(search, "embed", lambda _: vector)
    with conn.transaction():
        conn.execute("SELECT set_app_context('admin', 1)")
        rows = conn.execute("""
            SELECT min(doc_id) FILTER (WHERE client_id = %s) AS visible,
                   min(doc_id) FILTER (WHERE client_id <> %s) AS hidden
            FROM document JOIN legal_case USING (case_id)
            """, (user.client_id, user.client_id)).fetchone()
        assert rows["visible"] and rows["hidden"]
        conn.execute("DELETE FROM document_chunk")
        conn.execute("INSERT INTO document_chunk (doc_id, chunk_no, chunk_text, embedding) "
                     "SELECT doc_id, 1, left(content_text, 500), %s::real[]::vector FROM document "
                     "WHERE doc_id IN (%s, %s)", (vector, rows["visible"], rows["hidden"]))

    query = {"q": "agreement terms", "mode": "semantic", "limit": 2}
    for token, expected in ((admin, sorted(rows.values())), (headers, [rows["visible"]])):
        response = client.get("/search", params=query, headers=token)
        assert response.status_code == 200, response.text
        docs = response.json()["documents"]
        assert [d["doc_id"] for d in docs] == expected
        assert all(d["rank"] == 1 and d["snippet"] for d in docs)
