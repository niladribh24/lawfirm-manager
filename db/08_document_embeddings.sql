BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

-- Keep embeddings on the document so reads and writes inherit its case policies.
ALTER TABLE document ADD COLUMN IF NOT EXISTS embedding vector(384);

CREATE OR REPLACE FUNCTION clear_stale_document_embedding() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.content_text IS DISTINCT FROM OLD.content_text THEN
        NEW.embedding := NULL;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_document_clear_embedding ON document;
CREATE TRIGGER trg_document_clear_embedding
BEFORE UPDATE OF content_text ON document
FOR EACH ROW EXECUTE FUNCTION clear_stale_document_embedding();

COMMIT;
