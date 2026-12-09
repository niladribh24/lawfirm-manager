-- =====================================================================================
-- 08_document_embeddings.sql — semantic search (pgvector): one embedding per CHUNK of a document.
--
-- The embedding model (all-MiniLM-L6-v2, 384 dimensions) reads at most 256 tokens. A whole document
-- (300-900 words) is longer, so one vector per document only covered its opening (header, parties,
-- addresses) and never the facts further down. nlp/embeddings.py therefore splits content_text into
-- overlapping chunks of ~200 tokens (50 tokens of overlap), embeds each one, and stores them here; a
-- search scores each document by its best-matching chunk (api/app/routers/search.py).
--
-- Chunks are written by the same NLP step as the analysis (nlp.jobs.run_document -> index_document),
-- with the requesting user's context; `make search-index` backfills documents that have none.
-- Row-Level Security: a chunk is visible / writable exactly when its document's case is.
-- =====================================================================================
BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

-- one vector per document (previous version of this file) is replaced by the chunks below
DROP TRIGGER IF EXISTS trg_document_clear_embedding ON document;
ALTER TABLE document DROP COLUMN IF EXISTS embedding;

CREATE TABLE IF NOT EXISTS document_chunk (
    doc_id     INT  NOT NULL REFERENCES document ON DELETE CASCADE,
    chunk_no   INT  NOT NULL CONSTRAINT chk_document_chunk_no CHECK (chunk_no > 0),
    chunk_text TEXT NOT NULL CONSTRAINT chk_document_chunk_text CHECK (btrim(chunk_text) <> ''),
    embedding  vector(384) NOT NULL,
    PRIMARY KEY (doc_id, chunk_no)
);

-- New text = old chunks are stale: drop them, so the document shows up as not indexed again.
-- SECURITY DEFINER: the clean-up must happen whoever edits the text.
CREATE OR REPLACE FUNCTION clear_stale_document_embedding() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF NEW.content_text IS DISTINCT FROM OLD.content_text THEN
        DELETE FROM document_chunk WHERE doc_id = NEW.doc_id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_document_clear_embedding
BEFORE UPDATE OF content_text ON document
FOR EACH ROW EXECUTE FUNCTION clear_stale_document_embedding();

-- Row-Level Security: follows the document's case (same helpers as nlp_analysis, db/04 + db/07)
ALTER TABLE document_chunk ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunk FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS chunk_select ON document_chunk;
DROP POLICY IF EXISTS chunk_insert ON document_chunk;
DROP POLICY IF EXISTS chunk_delete ON document_chunk;
CREATE POLICY chunk_select ON document_chunk FOR SELECT USING (can_read_case(_doc_case(doc_id)));
CREATE POLICY chunk_insert ON document_chunk FOR INSERT WITH CHECK (can_write_case(_doc_case(doc_id)));
CREATE POLICY chunk_delete ON document_chunk FOR DELETE USING (can_write_case(_doc_case(doc_id)));

GRANT SELECT ON document_chunk TO role_admin, role_lawyer, role_client;
GRANT INSERT, DELETE ON document_chunk TO role_admin, role_lawyer;

COMMIT;
