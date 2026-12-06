"""Local English document and query embeddings for cosine search."""
from threading import Lock

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
_model = None
_lock = Lock()


def embed(text: str) -> list[float]:
    global _model
    # Serialize inference across API workers and load the model only once per process.
    with _lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer

            _model = SentenceTransformer(MODEL, revision=REVISION, device="cpu")
        return _model.encode(text, normalize_embeddings=True).tolist()


def index_document(conn, set_context, doc_id: int, text: str) -> bool:
    if not text.strip():
        return False
    vector = embed(text)
    with conn.transaction():
        set_context(conn)
        # A concurrent content edit invalidates this result. A retry can index the new text.
        result = conn.execute(
            "UPDATE document SET embedding = %s::real[]::vector "
            "WHERE doc_id = %s AND content_text = %s AND embedding IS NULL",
            (vector, doc_id, text),
        )
    return result.rowcount == 1
