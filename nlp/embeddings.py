"""Local English embeddings for semantic search, stored per chunk (db/08: document_chunk).

all-MiniLM-L6-v2 reads at most 256 tokens; anything after that is silently cut off. Documents are
longer (300-900 words), so each document is split into overlapping chunks of CHUNK_TOKENS model tokens
(CHUNK_OVERLAP shared with the previous chunk) and every chunk gets its own vector. A query is scored
against every chunk; a document's score is its best chunk's (api/app/routers/search.py).
"""
from threading import Lock

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
CHUNK_TOKENS = 200        # + [CLS] and [SEP] stays inside the model's 256-token window
CHUNK_OVERLAP = 50
_model = None
_lock = Lock()


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(MODEL, revision=REVISION, device="cpu")
    return _model


def embed(text: str) -> list[float]:
    # Serialize inference across API workers and load the model only once per process.
    with _lock:
        return _get_model().encode(text, normalize_embeddings=True).tolist()


def embed_many(texts: list[str]) -> list[list[float]]:
    with _lock:
        return _get_model().encode(texts, normalize_embeddings=True, batch_size=16).tolist()


def chunk_text(text: str, size: int = CHUNK_TOKENS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Overlapping slices of `text`, each at most `size` model tokens, cut at token boundaries
    (the slices are taken from the original text, so spacing and line breaks are kept)."""
    if not text.strip():
        return []
    with _lock:
        enc = _get_model().tokenizer(text, add_special_tokens=False, return_offsets_mapping=True, verbose=False)
    offsets = enc["offset_mapping"]
    if not offsets:
        return []
    chunks, start, step = [], 0, size - overlap
    while True:
        end = min(start + size, len(offsets))
        piece = text[offsets[start][0]:offsets[end - 1][1]].strip()
        if piece:
            chunks.append(piece)
        if end == len(offsets):
            return chunks
        start += step


def _first(row):
    return None if row is None else (next(iter(row.values())) if isinstance(row, dict) else row[0])


def index_document(conn, set_context, doc_id: int, text: str) -> bool:
    """Store the chunks + vectors of one document. Returns False (and writes nothing) if the document
    is already indexed or its text changed meanwhile (an edit deletes its chunks, db/08)."""
    if not text.strip():
        return False
    with conn.transaction():
        set_context(conn)
        if _first(conn.execute("SELECT EXISTS (SELECT 1 FROM document_chunk WHERE doc_id = %s)", (doc_id,)).fetchone()):
            return False
    chunks = chunk_text(text)
    vectors = embed_many(chunks)
    with conn.transaction():
        set_context(conn)
        # lock the document: the text must still be the one we embedded, and nobody indexed it meanwhile
        same = _first(conn.execute("SELECT content_text = %s FROM document WHERE doc_id = %s FOR UPDATE",
                                   (text, doc_id)).fetchone())
        if not same or _first(conn.execute("SELECT EXISTS (SELECT 1 FROM document_chunk WHERE doc_id = %s)",
                                           (doc_id,)).fetchone()):
            return False
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO document_chunk (doc_id, chunk_no, chunk_text, embedding) "
                            "VALUES (%s, %s, %s, %s::real[]::vector)",
                            [(doc_id, i, c, v) for i, (c, v) in enumerate(zip(chunks, vectors), 1)])
    return True
