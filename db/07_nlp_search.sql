-- =====================================================================================
-- 07_nlp_search.sql — Document Analysis (D8 NLP Insights): status flow, analysis storage,
--                     write functions, privileges.  (Semantic search objects are added in phase 3.)
--
-- Applied by scripts/db.sh after 01..06, one statement at a time (psql -f, no --single-transaction),
-- and by docker-entrypoint-initdb.d the same way. That matters for section 1 below.
-- =====================================================================================
SET client_min_messages = warning;

-- -------------------------------------------------------------------------------------
-- 1. analysis_status gains Processing and Failed:  Pending -> Processing -> Done | Failed
--    ALTER TYPE ... ADD VALUE cannot be used by later statements of the SAME transaction.
--    These are top-level statements and psql runs in autocommit, so each one commits before
--    anything below (the CHECK and trigger in section 2) refers to the new values.
--    Do NOT wrap this file in BEGIN/COMMIT or run it with psql -1.
-- -------------------------------------------------------------------------------------
ALTER TYPE analysis_status ADD VALUE IF NOT EXISTS 'Processing' AFTER 'Pending';
ALTER TYPE analysis_status ADD VALUE IF NOT EXISTS 'Failed' AFTER 'Done';

-- -------------------------------------------------------------------------------------
-- 2. document: error text on Failed, start time and claim token of the current run, who queued
--    the analysis, legal transitions only
--
--    analysis_claim: a fresh UUID each time a worker moves the document Pending -> Processing,
--      cleared when it leaves Processing. save_nlp_analysis() / fail_document_analysis() must quote
--      it, so a worker whose run was reclaimed (or re-queued by an admin) cannot store a late result
--      over a newer run: its token no longer matches and the database refuses with P0001.
--    analysis_requested_by: the app_user who queued the analysis (the uploader, or whoever asked
--      for a re-analyse). Reclaiming a stale run keeps it, so the run is retried as that user.
--      NULL for rows loaded without an app context (the seed); those run as NLP_RUN_AS.
--    Both are maintained by the trigger below; setting them directly raises P0001.
-- -------------------------------------------------------------------------------------
ALTER TABLE document
    ADD COLUMN analysis_error        TEXT,
    ADD COLUMN analysis_started_at   TIMESTAMPTZ,
    ADD COLUMN analysis_claim        UUID,
    ADD COLUMN analysis_requested_by INT REFERENCES app_user (user_id) ON DELETE SET NULL,
    ADD CONSTRAINT chk_document_analysis_error
        CHECK ((analysis_status = 'Failed') = (analysis_error IS NOT NULL)
               AND (analysis_error IS NULL OR length(analysis_error) BETWEEN 1 AND 2000)),
    ADD CONSTRAINT chk_document_analysis_claim
        CHECK ((analysis_status = 'Processing') = (analysis_claim IS NOT NULL));

-- Allowed moves (anything else raises P0001):
--   INSERT                 -> Pending only
--   Pending    -> Processing                 (a worker claims the document)
--   Processing -> Done                       (only if an analysis was saved during this run)
--   Processing -> Failed                     (analysis_error required, by the CHECK above)
--   Processing -> Pending                    (admin re-queues a stuck run)
--   Done | Failed -> Pending                 (re-analyse)
-- Claim token: new on -> Processing, NULL otherwise. Requester: app_user_id() on INSERT and on
-- -> Pending, except that reclaim_stale_analyses() (which sets app.nlp_reclaim) keeps the old one.
CREATE FUNCTION trg_document_analysis_status() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    o text := CASE WHEN TG_OP = 'UPDATE' THEN OLD.analysis_status::text END;
    n text := NEW.analysis_status::text;
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF n <> 'Pending' THEN
            PERFORM app_fail(format('A new document must start with analysis_status Pending (got %s)', n),
                             'Documents are analysed after upload: Pending -> Processing -> Done | Failed.');
        END IF;
        NEW.analysis_error := NULL;
        NEW.analysis_started_at := NULL;
        NEW.analysis_claim := NULL;
        NEW.analysis_requested_by := app_user_id();
        RETURN NEW;
    END IF;
    IF o = n THEN                                      -- status untouched: the run's bookkeeping stays
        IF NEW.analysis_claim IS DISTINCT FROM OLD.analysis_claim
           OR NEW.analysis_requested_by IS DISTINCT FROM OLD.analysis_requested_by THEN
            PERFORM app_fail(format('analysis_claim / analysis_requested_by of document %s cannot be set directly',
                                    NEW.doc_id),
                             'They change only with the analysis status: start_document_analysis(), '
                             'request_reanalysis(), reclaim_stale_analyses().');
        END IF;
        RETURN NEW;
    END IF;
    IF NOT ((o = 'Pending'    AND n = 'Processing') OR
            (o = 'Processing' AND n IN ('Done', 'Failed', 'Pending')) OR
            (o IN ('Done', 'Failed') AND n = 'Pending')) THEN
        PERFORM app_fail(format('Illegal analysis status change for document %s: %s -> %s', NEW.doc_id, o, n),
                         'Allowed: Pending -> Processing -> Done | Failed; Done | Failed -> Pending (re-analyse).');
    END IF;
    IF n = 'Processing' THEN
        NEW.analysis_started_at := now();
        NEW.analysis_claim := gen_random_uuid();       -- invalidates any earlier run's token
    ELSE
        NEW.analysis_claim := NULL;
    END IF;
    IF n = 'Pending' AND NOT (o = 'Processing' AND current_setting('app.nlp_reclaim', true) = 'on') THEN
        NEW.analysis_requested_by := app_user_id();    -- re-analyse: whoever asked
    ELSE
        NEW.analysis_requested_by := OLD.analysis_requested_by;
    END IF;
    IF n = 'Done' AND NOT EXISTS (SELECT 1 FROM nlp_analysis a
                                  WHERE a.doc_id = NEW.doc_id AND a.analyzed_on >= OLD.analysis_started_at) THEN
        PERFORM app_fail(format('Document %s cannot be marked Done: no analysis was saved for this run', NEW.doc_id),
                         'Store the result with save_nlp_analysis(), which also sets the status.');
    END IF;
    IF n <> 'Failed' THEN
        NEW.analysis_error := NULL;                    -- leaving Failed clears the old error
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_document_analysis_status
    BEFORE INSERT OR UPDATE OF analysis_status, analysis_claim, analysis_requested_by ON document
    FOR EACH ROW EXECUTE FUNCTION trg_document_analysis_status();

-- -------------------------------------------------------------------------------------
-- 3. nlp_analysis: reuse entities / key_clauses / citations / predicted_type / confidence /
--    urgency_flag / model_version / analyzed_on; add only dates, sections, deadlines and the
--    case-type score breakdown. Each run INSERTs a new analysis_no (history is kept).
--
--    JSON shapes (enforced by CHECK; see nlp/extract.py for producers):
--      entities    {"parties": [{"name", "kind", "role", "role_label"}...]}
--                  role = a party_role value (Petitioner, Respondent, Accused, Complainant, Witness) or null;
--                  role_label = the document's own word (Plaintiff, Lessor, Customer ...) or null
--      key_clauses [{"number", "heading", "type"}...]      type: one of the six clause labels or null
--      citations   [{"text", "reporter"}...]               case law, e.g. (2009) 6 SCC 799
--      sections    [{"text", "kind"}...]                   statutes, e.g. Section 302 IPC
--      dates       [{"date", "text", "sentence"}...]       date = ISO yyyy-mm-dd
--      deadlines   [{"date", "trigger", "sentence", "urgent_at_upload"}...]
--                  (the extractor also writes status / days_left as of the analysis; views recompute
--                   them from "date" against app_today(), so they never go stale)
--      type_scores {"scores": {"Civil": n, ...}, "evidence": {"Civil": ["agreement x3 (+6)", ...], ...}}
--                  why predicted_type won: the keyword / statute hits behind each score
-- -------------------------------------------------------------------------------------
CREATE FUNCTION nlp_items_have(p_arr jsonb, p_keys text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT jsonb_typeof(p_arr) = 'array'
       AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(p_arr) e
                       WHERE jsonb_typeof(e) <> 'object' OR NOT (e ?& p_keys))
$$;

CREATE FUNCTION nlp_iso_dates(p_arr jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT NOT EXISTS (SELECT 1 FROM jsonb_array_elements(p_arr) e
                       WHERE coalesce(e->>'date', '') !~ '^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$')
$$;

-- every party's role is null or a party_role value (the same vocabulary as case_party.party_role)
CREATE FUNCTION nlp_party_roles_ok(p_parties jsonb) RETURNS boolean
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT NOT EXISTS (SELECT 1 FROM jsonb_array_elements(p_parties) e
                       WHERE (jsonb_typeof(e->'role') = 'string'
                              AND NOT (e->>'role' = ANY (enum_range(NULL::party_role)::text[])))
                          OR coalesce(jsonb_typeof(e->'role'), 'missing') NOT IN ('string', 'null')
                          OR coalesce(jsonb_typeof(e->'role_label'), 'missing') NOT IN ('string', 'null'))
$$;

ALTER TABLE nlp_analysis
    ALTER COLUMN entities SET DEFAULT '{"parties": []}'::jsonb,
    ADD COLUMN dates       JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN sections    JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN deadlines   JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN type_scores JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD CONSTRAINT chk_nlp_entities    CHECK (jsonb_typeof(entities) = 'object'
                                              AND nlp_items_have(entities->'parties', '{name,kind,role,role_label}')
                                              AND nlp_party_roles_ok(entities->'parties')),
    ADD CONSTRAINT chk_nlp_key_clauses CHECK (nlp_items_have(key_clauses, '{number,heading,type}')),
    ADD CONSTRAINT chk_nlp_citations   CHECK (nlp_items_have(citations, '{text,reporter}')),
    ADD CONSTRAINT chk_nlp_sections    CHECK (nlp_items_have(sections, '{text,kind}')),
    ADD CONSTRAINT chk_nlp_dates       CHECK (nlp_items_have(dates, '{date,text,sentence}') AND nlp_iso_dates(dates)),
    ADD CONSTRAINT chk_nlp_deadlines   CHECK (nlp_items_have(deadlines, '{date,trigger,sentence,urgent_at_upload}')
                                              AND nlp_iso_dates(deadlines)),
    ADD CONSTRAINT chk_nlp_type_scores CHECK (jsonb_typeof(type_scores) = 'object'),
    ADD CONSTRAINT chk_nlp_model_version CHECK (btrim(model_version) <> ''),
    ADD CONSTRAINT chk_nlp_type_needs_confidence CHECK ((predicted_type IS NULL) = (confidence IS NULL));

-- GIN (jsonb_path_ops) for containment lookups, e.g. every document citing a judgment:
--   SELECT doc_id FROM nlp_analysis WHERE citations @> '[{"text": "(2009) 6 SCC 799"}]';
CREATE INDEX idx_nlp_entities_gin  ON nlp_analysis USING gin (entities  jsonb_path_ops);
CREATE INDEX idx_nlp_citations_gin ON nlp_analysis USING gin (citations jsonb_path_ops);
CREATE INDEX idx_nlp_sections_gin  ON nlp_analysis USING gin (sections  jsonb_path_ops);
CREATE INDEX idx_nlp_deadlines_gin ON nlp_analysis USING gin (deadlines jsonb_path_ops);
CREATE INDEX idx_document_analysis_processing ON document (analysis_started_at) WHERE analysis_status = 'Processing';

-- -------------------------------------------------------------------------------------
-- 4. Write path. nlp_analysis stays admin-only for direct DML (04_security.sql); admins AND the
--    case's lawyers write through these SECURITY DEFINER functions, which do their own checks
--    (same pattern as generate_invoice / record_payment).
-- -------------------------------------------------------------------------------------
-- Locks the document and checks the caller may work on its case. Hidden == missing.
CREATE FUNCTION _nlp_document_for_write(p_doc_id int) RETURNS document
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE d document;
BEGIN
    PERFORM assert_role('admin', 'lawyer');
    SELECT * INTO d FROM document WHERE doc_id = p_doc_id FOR UPDATE;
    IF NOT FOUND OR NOT _case_writable(d.case_id) THEN
        PERFORM app_fail(format('Document %s not found', p_doc_id),
                         'Only admins and lawyers assigned to the case can analyse its documents.');
    END IF;
    RETURN d;
END $$;

-- Pending -> Processing. Returns the run's claim token, or NULL (changing nothing) if the
-- document is not Pending, so two workers can race for the same document safely.
CREATE FUNCTION start_document_analysis(p_doc_id int) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    d       document := _nlp_document_for_write(p_doc_id);
    v_claim uuid;
BEGIN
    IF d.analysis_status <> 'Pending' THEN
        RETURN NULL;
    END IF;
    UPDATE document SET analysis_status = 'Processing' WHERE doc_id = p_doc_id
    RETURNING analysis_claim INTO v_claim;
    RETURN v_claim;
END $$;

-- The run holding p_claim is still the document's current run (it is Processing with that token).
-- A reclaimed or re-queued run's worker gets P0001 here and must discard its result.
CREATE FUNCTION _nlp_check_claim(d document, p_claim uuid) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    IF d.analysis_status <> 'Processing' OR p_claim IS NULL OR d.analysis_claim IS DISTINCT FROM p_claim THEN
        PERFORM app_fail(format('Analysis run %s of document %s is no longer current (document is %s)',
                                coalesce(p_claim::text, '(no claim)'), d.doc_id, d.analysis_status),
                         'The run was reclaimed or re-queued after it started; its result is discarded. '
                         'Pass the token returned by start_document_analysis().');
    END IF;
END $$;

-- Processing -> Failed, with the error message kept on the document.
CREATE FUNCTION fail_document_analysis(p_doc_id int, p_claim uuid, p_error text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE d document := _nlp_document_for_write(p_doc_id);
BEGIN
    PERFORM _nlp_check_claim(d, p_claim);
    UPDATE document SET analysis_status = 'Failed',
                        analysis_error = left(coalesce(nullif(btrim(p_error), ''), 'Unknown error'), 2000)
    WHERE doc_id = p_doc_id;
END $$;

-- Done | Failed -> Pending (admin or the case's lawyer). Pending is left as it is.
-- Processing -> Pending only for an admin (re-queues a run that died).
CREATE FUNCTION request_reanalysis(p_doc_id int) RETURNS analysis_status
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE d document := _nlp_document_for_write(p_doc_id);
BEGIN
    IF d.analysis_status = 'Processing' AND app_role() <> 'admin' THEN
        PERFORM app_fail(format('Document %s is being analysed right now', p_doc_id),
                         'Wait for it to finish; only an admin can re-queue a stuck run.');
    END IF;
    IF d.analysis_status <> 'Pending' THEN
        UPDATE document SET analysis_status = 'Pending' WHERE doc_id = p_doc_id;
    END IF;
    RETURN 'Pending'::analysis_status;
END $$;

-- Stores one extractor result (the JSON from nlp/extract.py) as the next analysis_no and moves the
-- document Processing -> Done. Validates the shape first so a bad payload gets a readable
-- P0001 + HINT instead of a bare CHECK violation.
CREATE FUNCTION save_nlp_analysis(p_doc_id int, p_claim uuid, p_model_version text, p_result jsonb) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    d       document := _nlp_document_for_write(p_doc_id);
    k       text;
    ct      jsonb;
    v_type  case_type;
    v_conf  numeric;
    v_no    int;
    v_bad   text;
BEGIN
    PERFORM _nlp_check_claim(d, p_claim);
    IF p_model_version IS NULL OR btrim(p_model_version) = '' THEN
        PERFORM app_fail('model_version is required', 'e.g. rules-1.0+en_core_web_sm-3.8.0');
    END IF;
    IF p_result IS NULL OR jsonb_typeof(p_result) <> 'object' THEN
        PERFORM app_fail('The analysis result must be a JSON object', 'See nlp/extract.py for the format.');
    END IF;
    FOREACH k IN ARRAY ARRAY['parties', 'dates', 'sections', 'citations', 'clauses', 'deadlines'] LOOP
        IF jsonb_typeof(p_result->k) IS DISTINCT FROM 'array' THEN
            PERFORM app_fail(format('The analysis result needs an array "%s"', k),
                             'Required keys: parties, dates, sections, citations, clauses, deadlines, case_type.');
        END IF;
    END LOOP;
    SELECT e->>'role' INTO v_bad
    FROM jsonb_array_elements(p_result->'parties') e
    WHERE NOT nlp_party_roles_ok(jsonb_build_array(e)) OR NOT (e ?& '{name,kind,role,role_label}')
    LIMIT 1;
    IF FOUND THEN
        PERFORM app_fail(format('Invalid party role "%s" in the analysis result', coalesce(v_bad, '(missing)')),
                         'Each party needs name, kind, role and role_label; role is null or one of '
                         'Petitioner, Respondent, Accused, Complainant, Witness.');
    END IF;
    -- every date must be a real calendar date, not just yyyy-mm-dd shaped
    SELECT e->>'date' INTO v_bad
    FROM jsonb_array_elements(p_result->'dates' || p_result->'deadlines') e
    WHERE (e->>'date') IS NULL OR pg_input_is_valid(e->>'date', 'date') IS NOT TRUE
    LIMIT 1;
    IF FOUND THEN
        PERFORM app_fail(format('Invalid date "%s" in the analysis result', v_bad), 'Dates must be ISO yyyy-mm-dd.');
    END IF;
    ct := p_result->'case_type';
    IF ct IS NOT NULL AND jsonb_typeof(ct) = 'object' AND ct->>'label' IS NOT NULL THEN
        IF NOT pg_input_is_valid(ct->>'label', 'case_type') THEN
            PERFORM app_fail(format('Unknown case type "%s"', ct->>'label'), 'Civil, Criminal, Property or Family.');
        END IF;
        v_type := (ct->>'label')::case_type;
        v_conf := round((ct->>'confidence')::numeric, 3);
        IF v_conf IS NULL OR v_conf NOT BETWEEN 0 AND 1 THEN
            PERFORM app_fail(format('Case-type confidence must be between 0 and 1 (got %s)', ct->>'confidence'),
                             'Send case_type.confidence as a number in [0, 1].');
        END IF;
    END IF;

    SELECT coalesce(max(analysis_no), 0) + 1 INTO v_no FROM nlp_analysis WHERE doc_id = p_doc_id;
    INSERT INTO nlp_analysis (doc_id, analysis_no, model_version, analyzed_on, summary, predicted_type, urgency_flag,
                              confidence, entities, key_clauses, citations, dates, sections, deadlines, type_scores)
    VALUES (p_doc_id, v_no, btrim(p_model_version), now(), nullif(btrim(coalesce(p_result->>'summary', '')), ''),
            v_type,
            EXISTS (SELECT 1 FROM jsonb_array_elements(p_result->'deadlines') e
                    WHERE (e->>'urgent_at_upload')::boolean),
            v_conf,
            jsonb_build_object('parties', p_result->'parties'),
            p_result->'clauses', p_result->'citations', p_result->'dates', p_result->'sections',
            p_result->'deadlines',
            jsonb_build_object('scores', coalesce(ct->'scores', '{}'::jsonb),
                               'evidence', coalesce(ct->'evidence', '{}'::jsonb)));
    UPDATE document SET analysis_status = 'Done' WHERE doc_id = p_doc_id;
    RETURN v_no;
END $$;

-- Processing -> Pending for runs that started more than p_minutes ago (the worker died: API restart,
-- killed `make nlp-run`, ...). Admin only. Called by `make nlp-run` and by the API at startup.
-- The old run's claim token is cleared, so if that worker is in fact still alive its late save is
-- refused. Returns each reclaimed doc_id with the user who queued it (requested_by keeps its value),
-- so the caller can analyse it again as that user; requester_active = false or a NULL requester
-- means: use the NLP_RUN_AS admin instead.
CREATE FUNCTION reclaim_stale_analyses(p_minutes int)
RETURNS TABLE (doc_id int, requested_by int, requester_username text, requester_role text,
               requester_lawyer_id int, requester_client_id int, requester_active boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM assert_role('admin');
    IF p_minutes IS NULL OR p_minutes < 1 THEN
        PERFORM app_fail(format('Stale-analysis timeout must be at least 1 minute (got %s)', p_minutes),
                         'Set NLP_STALE_MINUTES to a positive number of minutes.');
    END IF;
    PERFORM set_config('app.nlp_reclaim', 'on', true);     -- the trigger keeps analysis_requested_by
    RETURN QUERY
        WITH r AS (
            UPDATE document d SET analysis_status = 'Pending'
            WHERE d.analysis_status = 'Processing'
              AND d.analysis_started_at < now() - make_interval(mins => p_minutes)
            RETURNING d.doc_id, d.analysis_requested_by)
        SELECT r.doc_id, r.analysis_requested_by, u.username::text, u.role::text, u.lawyer_id, u.client_id,
               coalesce(u.is_active, false)
        FROM r LEFT JOIN app_user u ON u.user_id = r.analysis_requested_by
        ORDER BY r.doc_id;
    PERFORM set_config('app.nlp_reclaim', '', true);
END $$;

-- -------------------------------------------------------------------------------------
-- 5. Privileges
-- -------------------------------------------------------------------------------------
GRANT EXECUTE ON FUNCTION nlp_items_have(jsonb, text[]), nlp_iso_dates(jsonb), nlp_party_roles_ok(jsonb)
    TO role_admin, role_lawyer, role_client;
GRANT EXECUTE ON FUNCTION _nlp_document_for_write(int), start_document_analysis(int),
                          _nlp_check_claim(document, uuid),
                          fail_document_analysis(int, uuid, text), request_reanalysis(int),
                          save_nlp_analysis(int, uuid, text, jsonb)
    TO role_admin, role_lawyer;
GRANT EXECUTE ON FUNCTION reclaim_stale_analyses(int) TO role_admin;
-- the new document columns are covered by the table-level grants in 04_security.sql

-- -------------------------------------------------------------------------------------
-- 6. Insights (read side). Both views are security_invoker: they run with the caller's
--    privileges, so the RLS policies of document / nlp_analysis / legal_case / client decide
--    which rows exist for the caller (a client sees only their own cases' insights).
--    Deadline status is recomputed from the stored date against app_today() at query time,
--    so it never goes stale (the extractor's own status/days_left are as of the analysis).
-- -------------------------------------------------------------------------------------
-- past < 0 <= urgent <= 7 < upcoming <= 30 < later   (days from app_today(); nlp/extract.py uses the same bands)
CREATE FUNCTION nlp_deadline_status(p_date date) RETURNS text
LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN p_date < app_today()      THEN 'past'
                WHEN p_date <= app_today() + 7  THEN 'urgent'
                WHEN p_date <= app_today() + 30 THEN 'upcoming'
                ELSE 'later' END
$$;

-- the stored deadlines with days_left / status recomputed for today, earliest first
CREATE FUNCTION nlp_deadlines_live(p_deadlines jsonb) RETURNS jsonb
LANGUAGE sql STABLE PARALLEL SAFE AS $$
    SELECT coalesce(jsonb_agg(e || jsonb_build_object('days_left', (e->>'date')::date - app_today(),
                                                      'status', nlp_deadline_status((e->>'date')::date))
                              ORDER BY e->>'date'), '[]'::jsonb)
    FROM jsonb_array_elements(coalesce(p_deadlines, '[]'::jsonb)) e
$$;

-- One row per document with its LATEST analysis (NULL columns while none exists yet).
CREATE VIEW v_case_document_insights WITH (security_invoker = true) AS
SELECT d.case_id,
       c.court_case_no,
       c.title                                     AS case_title,
       c.case_type,
       d.doc_id,
       d.title,
       d.doc_type,
       d.upload_date,
       d.analysis_status,
       d.analysis_error,
       a.analysis_no,
       a.model_version,
       a.analyzed_on,
       a.summary,
       a.predicted_type,
       a.confidence,
       a.urgency_flag,
       (a.predicted_type IS NOT NULL AND a.predicted_type <> c.case_type) AS type_mismatch,
       coalesce(a.entities->'parties', '[]'::jsonb) AS parties,
       coalesce(a.dates, '[]'::jsonb)               AS dates,
       coalesce(a.sections, '[]'::jsonb)            AS sections,
       coalesce(a.citations, '[]'::jsonb)           AS citations,
       coalesce(a.key_clauses, '[]'::jsonb)         AS clauses,
       nlp_deadlines_live(a.deadlines)              AS deadlines,
       coalesce(a.type_scores, '{}'::jsonb)         AS type_scores
FROM document d
JOIN legal_case c ON c.case_id = d.case_id
LEFT JOIN LATERAL (SELECT * FROM nlp_analysis n
                   WHERE n.doc_id = d.doc_id
                   ORDER BY n.analysis_no DESC
                   LIMIT 1) a ON true;

-- Every deadline from today on (latest analysis of each document, cases not Closed), with the
-- case, its client and its Lead lawyer. The Dashboard card reads status = 'urgent'.
CREATE VIEW v_upcoming_deadlines WITH (security_invoker = true) AS
SELECT (e->>'date')::date                               AS deadline_date,
       (e->>'date')::date - app_today()                 AS days_left,
       nlp_deadline_status((e->>'date')::date)          AS status,
       e->>'trigger'                                    AS trigger,
       e->>'sentence'                                   AS sentence,
       coalesce((e->>'primary')::boolean, false)        AS is_primary,
       d.doc_id,
       d.title                                          AS doc_title,
       d.doc_type,
       c.case_id,
       c.court_case_no,
       c.title                                          AS case_title,
       c.case_type,
       c.priority,
       c.client_id,
       concat_ws(' ', cl.fname, cl.lname)               AS client_name,
       la.lawyer_id                                     AS lead_lawyer_id,
       concat_ws(' ', l.fname, l.lname)                 AS lead_lawyer_name
FROM document d
JOIN legal_case c ON c.case_id = d.case_id AND c.status <> 'Closed'
CROSS JOIN LATERAL (SELECT n.deadlines FROM nlp_analysis n
                    WHERE n.doc_id = d.doc_id
                    ORDER BY n.analysis_no DESC
                    LIMIT 1) a
CROSS JOIN LATERAL jsonb_array_elements(a.deadlines) e
LEFT JOIN client cl          ON cl.client_id = c.client_id
LEFT JOIN case_assignment la ON la.case_id = c.case_id AND la.role = 'Lead'
LEFT JOIN lawyer l           ON l.lawyer_id = la.lawyer_id
WHERE (e->>'date')::date >= app_today();

GRANT EXECUTE ON FUNCTION nlp_deadline_status(date), nlp_deadlines_live(jsonb) TO role_admin, role_lawyer, role_client;
GRANT SELECT ON v_case_document_insights, v_upcoming_deadlines TO role_admin, role_lawyer, role_client;
