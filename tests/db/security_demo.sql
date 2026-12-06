-- =====================================================================================
-- tests/db/security_demo.sql — roles, privileges and Row-Level Security in action
-- Run as the API login (NOT the owner):   make demo-security   (psql -U app_api ...)
--
-- Every step asserts its result; anything unexpected raises SQLSTATE ZX999 and psql exits
-- non-zero. All writes are rolled back, so the demo can be re-run.
-- =====================================================================================
\set ON_ERROR_STOP on
\set QUIET on
\pset pager off
\set VERBOSITY terse
SET client_min_messages = notice;

\echo
\echo '======== S0: who am I? ========'
SELECT current_user AS connected_as, r.rolsuper AS superuser, r.rolbypassrls AS bypass_rls,
       r.rolinherit AS inherits_privileges,
       (SELECT string_agg(g.rolname, ', ' ORDER BY g.rolname) FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid
         WHERE m.member = r.oid) AS member_of
FROM pg_roles r WHERE r.rolname = current_user;

DO $$
BEGIN
    IF current_user <> 'app_api' THEN
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'run this demo as app_api, not ' || current_user;
    END IF;
    BEGIN
        PERFORM 1 FROM legal_case LIMIT 1;
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: app_api read legal_case without a context';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S0a app_api SELECT legal_case without set_app_context -> DENIED: %', SQLERRM;
    END;
    PERFORM set_config('app.role', 'admin', true);          -- forging the setting alone grants nothing
    BEGIN
        PERFORM 1 FROM legal_case LIMIT 1;
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: forged app.role gave access';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S0b forged app.role=admin without SET ROLE                 -> DENIED: %', SQLERRM;
    END;
    BEGIN
        PERFORM set_app_context('admin', 999999);
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: context accepted for a non-existent user';
    EXCEPTION WHEN raise_exception THEN
        RAISE NOTICE 'S0c set_app_context for a non-existent app_user              -> REJECTED: %', SQLERRM;
    END;
END $$;

-- -------------------------------------------------------------------------------------
-- Admin context: pick the demo actors and count everything
-- -------------------------------------------------------------------------------------
BEGIN;
SELECT set_app_context('admin', (1)) AS ctx \gset
\echo
\echo '======== S1: same SELECTs under three contexts ========'
\echo :ctx
SELECT a.lawyer_id AS lw_id, u.user_id AS lw_uid, count(*) AS lw_cases
FROM case_assignment a JOIN app_user u ON u.lawyer_id = a.lawyer_id
GROUP BY a.lawyer_id, u.user_id ORDER BY count(*) DESC, a.lawyer_id LIMIT 1 \gset
SELECT min(c.case_id) AS other_case FROM legal_case c
WHERE NOT EXISTS (SELECT 1 FROM case_assignment a WHERE a.case_id = c.case_id AND a.lawyer_id = :lw_id) \gset
SELECT min(a.case_id) AS own_case FROM case_assignment a JOIN legal_case c USING (case_id)
WHERE a.lawyer_id = :lw_id AND c.status <> 'Closed' AND c.priority <> 'Urgent' \gset
SELECT i.client_id AS cl_id, u.user_id AS cl_uid, i.invoice_id AS cl_inv
FROM invoice i JOIN app_user u ON u.client_id = i.client_id
WHERE i.status <> 'Paid' ORDER BY i.invoice_id LIMIT 1 \gset
SELECT min(invoice_id) AS foreign_inv FROM invoice WHERE client_id <> :cl_id \gset
SELECT (SELECT count(*) FROM legal_case) AS a_cases, (SELECT count(*) FROM hearing) AS a_hearings,
       (SELECT count(*) FROM document) AS a_docs, (SELECT count(*) FROM invoice) AS a_invoices,
       (SELECT count(*) FROM client) AS a_clients, (SELECT count(*) FROM case_note) AS a_notes,
       (SELECT count(*) FROM v_case_summary) AS a_view \gset
COMMIT;

-- -------------------------------------------------------------------------------------
-- Lawyer context
-- -------------------------------------------------------------------------------------
BEGIN;
SELECT set_app_context('lawyer', :lw_uid, :lw_id) AS ctx \gset
\echo :ctx
SELECT (SELECT count(*) FROM legal_case) AS l_cases, (SELECT count(*) FROM hearing) AS l_hearings,
       (SELECT count(*) FROM document) AS l_docs, (SELECT count(*) FROM invoice) AS l_invoices,
       (SELECT count(*) FROM client) AS l_clients, (SELECT count(*) FROM case_note) AS l_notes,
       (SELECT count(*) FROM v_case_summary) AS l_view \gset
ROLLBACK;

-- -------------------------------------------------------------------------------------
-- Client context
-- -------------------------------------------------------------------------------------
BEGIN;
SELECT set_app_context('client', :cl_uid, NULL, :cl_id) AS ctx \gset
\echo :ctx
SELECT (SELECT count(*) FROM legal_case) AS c_cases, (SELECT count(*) FROM hearing) AS c_hearings,
       (SELECT count(*) FROM document) AS c_docs, (SELECT count(*) FROM invoice) AS c_invoices,
       (SELECT count(*) FROM client) AS c_clients, (SELECT count(*) FROM v_case_summary) AS c_view \gset
ROLLBACK;

\set QUIET off
SELECT 'admin'              AS context, :a_cases AS legal_case, :a_hearings AS hearing, :a_docs AS document,
       :a_invoices AS invoice, :a_clients AS client, :a_notes::text AS case_note, :a_view AS v_case_summary
UNION ALL
SELECT 'lawyer ' || :lw_id, :l_cases, :l_hearings, :l_docs, :l_invoices, :l_clients, :l_notes::text, :l_view
UNION ALL
SELECT 'client ' || :cl_id, :c_cases, :c_hearings, :c_docs, :c_invoices, :c_clients, 'no privilege', :c_view;
\set QUIET on

SELECT (:a_cases = 100 AND :l_cases = :lw_cases AND :l_cases < :a_cases AND :c_cases BETWEEN 1 AND :l_cases + 100
        AND :c_cases < :a_cases AND :c_clients = 1 AND :l_view = :l_cases AND :c_view = :c_cases
        AND :l_notes < :a_notes AND :l_invoices < :a_invoices AND :c_invoices < :a_invoices) AS s1_ok \gset
\if :s1_ok
    \echo 'S1 PASS: admin sees every row; the lawyer sees only assigned cases; the client sees only their own (views too).'
\else
    DO $$ BEGIN RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'S1 FAILED: row counts do not show RLS isolation'; END $$;
\endif

-- -------------------------------------------------------------------------------------
-- S2: a lawyer cannot read or change another lawyer's case
-- -------------------------------------------------------------------------------------
\echo
\echo '======== S2: lawyer vs. a case they are not assigned to ========'
BEGIN;
SELECT set_app_context('lawyer', :lw_uid, :lw_id) AS _ \gset
SELECT set_config('demo.other_case', :'other_case', true) AS _ \gset
SELECT count(*) AS seen FROM legal_case WHERE case_id = :other_case \gset
WITH u AS (UPDATE legal_case SET priority = 'Low' WHERE case_id = :other_case RETURNING 1) SELECT count(*) AS updated FROM u \gset
\echo 'S2a lawyer' :lw_id 'SELECT case' :other_case '-> rows visible:' :seen '  UPDATE -> rows changed:' :updated
SELECT (:seen = 0 AND :updated = 0) AS s2_ok \gset
\if :s2_ok
    \echo 'S2a PASS: the case is invisible and cannot be updated (RLS)'
\else
    DO $$ BEGIN RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'S2 FAILED: lawyer saw or changed a foreign case'; END $$;
\endif
DO $$
BEGIN
    BEGIN
        PERFORM schedule_hearing(current_setting('demo.other_case')::int, app_today() + 10, 'Arguments', 1);
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: lawyer scheduled a hearing on a foreign case';
    EXCEPTION WHEN raise_exception THEN
        RAISE NOTICE 'S2b lawyer calls schedule_hearing() on that case        -> REJECTED: %', SQLERRM;
    END;
    BEGIN
        PERFORM password_hash FROM app_user LIMIT 1;
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: lawyer read password hashes';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S2c lawyer SELECT app_user.password_hash                 -> DENIED: %', SQLERRM;
    END;
    PERFORM username FROM app_user LIMIT 1;
    RAISE NOTICE 'S2d lawyer SELECT app_user.username (directory columns)  -> allowed';
    BEGIN
        DELETE FROM case_note WHERE note_id = 1;
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: lawyer deleted a note';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S2e lawyer DELETE FROM case_note                         -> DENIED: %', SQLERRM;
    END;
    BEGIN
        INSERT INTO invoice (case_id, client_id, period_start, period_end, issue_date, due_date, subtotal, gst_amount, total_amount)
        VALUES (1, 1, '2026-10-01', '2026-10-31', '2026-11-01', '2026-12-01', 100, 18, 118);
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: lawyer inserted an invoice directly';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S2f lawyer INSERT INTO invoice (must use generate_invoice) -> DENIED: %', SQLERRM;
    END;
END $$;
ROLLBACK;

-- -------------------------------------------------------------------------------------
-- S3: client limits
-- -------------------------------------------------------------------------------------
\echo
\echo '======== S3: client limits ========'
BEGIN;
SELECT set_app_context('client', :cl_uid, NULL, :cl_id) AS _ \gset
SELECT set_config('demo.foreign_inv', :'foreign_inv', true) AS _ \gset
DO $$
BEGIN
    BEGIN
        PERFORM 1 FROM case_note LIMIT 1;
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: client read case_note';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S3a client SELECT case_note                              -> DENIED: %', SQLERRM;
    END;
    BEGIN
        PERFORM 1 FROM time_entry LIMIT 1;
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: client read time_entry';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S3b client SELECT time_entry                             -> DENIED: %', SQLERRM;
    END;
    BEGIN
        INSERT INTO payment (invoice_id, payment_no, amount, pay_date, mode) VALUES (1, 99, 100, app_today(), 'UPI');
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: client inserted a payment directly';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S3c client INSERT INTO payment                           -> DENIED: %', SQLERRM;
    END;
    IF EXISTS (SELECT 1 FROM invoice WHERE invoice_id = current_setting('demo.foreign_inv')::int) THEN
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: client sees another client''s invoice';
    END IF;
    RAISE NOTICE 'S3d client SELECT another client''s invoice                -> 0 rows (RLS)';
    BEGIN
        PERFORM record_payment(current_setting('demo.foreign_inv')::int, 100, 'UPI');
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: client paid another client''s invoice';
    EXCEPTION WHEN raise_exception THEN
        RAISE NOTICE 'S3e client record_payment() on another client''s invoice -> REJECTED: %', SQLERRM;
    END;
END $$;
\echo 'S3f client pays their own invoice through record_payment() (SECURITY DEFINER, row lock, status refresh):'
\set QUIET off
SELECT * FROM record_payment(:cl_inv, 100.00, 'UPI');
\set QUIET on
ROLLBACK;

-- -------------------------------------------------------------------------------------
-- S4: audit trail of an update
-- -------------------------------------------------------------------------------------
\echo
\echo '======== S4: audit_log after an update ========'
BEGIN;
SELECT set_app_context('lawyer', :lw_uid, :lw_id) AS _ \gset
UPDATE legal_case SET priority = 'Urgent' WHERE case_id = :own_case;
\echo 'lawyer' :lw_id '(app_user' :lw_uid ') ran: UPDATE legal_case SET priority = ''Urgent'' WHERE case_id =' :own_case
SELECT set_app_context('admin', 1) AS _ \gset
\set QUIET off
SELECT audit_id, table_name, operation, row_pk, changed_by,
       old_data ->> 'priority' AS old_priority, new_data ->> 'priority' AS new_priority
FROM audit_log WHERE changed_at = now() ORDER BY audit_id;
\set QUIET on
SELECT count(*) = 1 AND bool_and(changed_by = :'lw_uid' AND new_data ->> 'priority' = 'Urgent') AS s4_ok
FROM audit_log WHERE changed_at = now() \gset
\if :s4_ok
    \echo 'S4 PASS: one audit row, attributed to the lawyer''s app_user id'
\else
    DO $$ BEGIN RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'S4 FAILED: audit row missing or misattributed'; END $$;
\endif
DO $$
BEGIN
    BEGIN
        DELETE FROM audit_log;
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'UNEXPECTED: admin deleted audit rows';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'S4b even an admin cannot DELETE FROM audit_log           -> DENIED: %', SQLERRM;
    END;
END $$;
ROLLBACK;

\echo
\echo '======== S5: document insights and semantic search visibility ========'
BEGIN;
SELECT set_app_context('admin', 1) AS _ \gset
SELECT min(d.doc_id) FILTER (WHERE c.client_id = :cl_id) AS own_doc,
       min(d.doc_id) FILTER (WHERE c.client_id <> :cl_id) AS foreign_doc
FROM document d JOIN legal_case c USING (case_id) \gset
UPDATE document SET embedding = array_prepend(1::real, array_fill(0::real, ARRAY[383]))::vector
WHERE doc_id IN (:own_doc, :foreign_doc);
SELECT set_app_context('client', :cl_uid, NULL, :cl_id) AS _ \gset
SELECT set_config('demo.own_doc', :'own_doc', true) AS _own,
       set_config('demo.foreign_doc', :'foreign_doc', true) AS _foreign \gset
DO $$
DECLARE
    own_doc int := current_setting('demo.own_doc')::int;
    foreign_doc int := current_setting('demo.foreign_doc')::int;
    query vector := array_prepend(1::real, array_fill(0::real, ARRAY[383]))::vector;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM v_case_document_insights WHERE doc_id = own_doc)
       OR EXISTS (SELECT 1 FROM v_case_document_insights WHERE doc_id = foreign_doc) THEN
        RAISE EXCEPTION 'Document insights did not respect client case visibility';
    END IF;
    IF (SELECT array_agg(doc_id ORDER BY embedding <=> query)
        FROM document WHERE doc_id IN (own_doc, foreign_doc) AND embedding IS NOT NULL)
       IS DISTINCT FROM ARRAY[own_doc] THEN
        RAISE EXCEPTION 'Semantic ranking did not respect client case visibility';
    END IF;
    BEGIN
        PERFORM request_reanalysis(own_doc);
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = 'Client queued re-analysis';
    EXCEPTION WHEN insufficient_privilege OR raise_exception THEN
        RAISE NOTICE 'Client re-analysis rejected';
    END;
    RAISE NOTICE 'Insights and semantic ranking only returned the client''s own document';
END $$;
ROLLBACK;

\echo 'SECURITY DEMO PASSED (all writes rolled back)'
