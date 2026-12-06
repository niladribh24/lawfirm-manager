-- =====================================================================================
-- tests/db/validation_demo.sql — live demo of constraints, triggers and procedure checks
-- Run as the database OWNER from the project root:   make demo-validation
--
--   PART 1  every row of data/invalid_rows/*.csv is inserted on its own (each attempt runs in a
--           plpgsql exception block = an implicit SAVEPOINT) and the exact error is printed
--   PART 2  a full happy-path case lifecycle through the procedures, interleaved with the
--           procedure checks that must reject bad input
--   PART 3  trigger behaviour (append-only audit log, delete protection, updated_at, audit rows,
--           invoice status refresh, hearing order)
--
-- Everything runs in ONE transaction that is rolled back at the end: the database is unchanged.
-- Exits non-zero if any bad input is ACCEPTED, rejected for the wrong reason, or a happy-path
-- step fails.
-- =====================================================================================
\set ON_ERROR_STOP on
\set QUIET on
\pset pager off
\set VERBOSITY terse
SET client_min_messages = notice;

BEGIN;
-- app.today is pinned to the dataset's reference date by scripts/load_data.sh; default it here too
SELECT set_config('app.today', coalesce(nullif(current_setting('app.today', true), ''), '2026-11-30'), true) AS _ \gset

CREATE TEMP SEQUENCE demo_test_no;
CREATE TEMP TABLE demo_result (test_no int, part text, title text, verdict text, message text);

-- -------------------------------------------------------------------------------------
-- helpers
-- -------------------------------------------------------------------------------------
-- Owner session acting as an application user (no SET ROLE, so the pg_temp helpers stay usable)
CREATE FUNCTION pg_temp.act_as(p_role text, p_user int, p_lawyer int DEFAULT NULL, p_client int DEFAULT NULL) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM set_config('app.role', p_role, true), set_config('app.user_id', p_user::text, true),
            set_config('app.lawyer_id', coalesce(p_lawyer::text, ''), true),
            set_config('app.client_id', coalesce(p_client::text, ''), true);
END $$;

CREATE FUNCTION pg_temp.travel(p_today date) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM set_config('app.today', p_today::text, true);
    RAISE NOTICE '        ... time passes: app_today() is now %', p_today;
END $$;

CREATE FUNCTION pg_temp.section(p_title text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE NOTICE '%', '';
    RAISE NOTICE '======== % ========', p_title;
END $$;

-- Runs p_sql, which MUST fail. Prints the error; flags it if it was accepted or failed for another reason.
CREATE FUNCTION pg_temp.expect_error(p_part text, p_title text, p_sql text, p_expect text DEFAULT NULL) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    n int := nextval('demo_test_no');
    m text; h text; st text; con text;
BEGIN
    BEGIN
        EXECUTE p_sql;
        RAISE EXCEPTION USING ERRCODE = 'ZX999', MESSAGE = '__accepted__';    -- undo the change, then report
    EXCEPTION WHEN OTHERS THEN
        GET STACKED DIAGNOSTICS m = MESSAGE_TEXT, h = PG_EXCEPTION_HINT, st = RETURNED_SQLSTATE, con = CONSTRAINT_NAME;
    END;
    IF st = 'ZX999' THEN
        RAISE NOTICE 'TEST %: % -> ACCEPTED  <<< UNEXPECTED', n, p_title;
        INSERT INTO demo_result VALUES (n, p_part, p_title, 'UNEXPECTED: accepted', NULL);
    ELSIF p_expect IS NOT NULL AND m NOT ILIKE '%' || p_expect || '%' AND coalesce(con, '') NOT ILIKE '%' || p_expect || '%' THEN
        RAISE NOTICE 'TEST %: % -> REJECTED FOR ANOTHER REASON  <<< UNEXPECTED: % (expected "%")', n, p_title, m, p_expect;
        INSERT INTO demo_result VALUES (n, p_part, p_title, 'UNEXPECTED: wrong reason', m);
    ELSE
        RAISE NOTICE '%', format('TEST %s: %s -> REJECTED: %s%s%s', n, p_title, m,
            CASE WHEN nullif(con, '') IS NOT NULL THEN format(' [constraint %s]', con) ELSE '' END,
            CASE WHEN h IS NOT NULL AND st = 'P0001' THEN format(E'\n          hint: %s', h) ELSE '' END);
        INSERT INTO demo_result VALUES (n, p_part, p_title, 'rejected', m);
    END IF;
END $$;

-- Runs p_sql (a query returning one value), which MUST succeed. Returns the value.
CREATE FUNCTION pg_temp.expect_ok(p_part text, p_title text, p_sql text) RETURNS text
LANGUAGE plpgsql AS $$
DECLARE
    n int := nextval('demo_test_no');
    v text; m text;
BEGIN
    BEGIN
        EXECUTE p_sql INTO v;
    EXCEPTION WHEN OTHERS THEN
        GET STACKED DIAGNOSTICS m = MESSAGE_TEXT;
        RAISE NOTICE 'TEST %: % -> FAILED  <<< UNEXPECTED: %', n, p_title, m;
        INSERT INTO demo_result VALUES (n, p_part, p_title, 'UNEXPECTED: failed', m);
        RETURN NULL;
    END;
    RAISE NOTICE 'TEST %: % -> OK: %', n, p_title, coalesce(v, '(done)');
    INSERT INTO demo_result VALUES (n, p_part, p_title, 'ok', v);
    RETURN v;
END $$;

-- =====================================================================================
-- PART 1 — data/invalid_rows/*.csv, one row at a time
-- =====================================================================================
CREATE FUNCTION pg_temp.make_stage(p_table text) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE cols text;
BEGIN
    SELECT string_agg(format('%I text', column_name), ', ' ORDER BY ordinal_position) INTO cols
    FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = p_table AND is_generated = 'NEVER'
      AND column_name NOT IN ('created_at', 'updated_at', 'is_active', 'analysis_error', 'analysis_started_at',
                              'analysis_claim', 'analysis_requested_by', 'embedding');
    EXECUTE format('CREATE TEMP TABLE %I (%s, violation text)', 'stg_' || p_table, cols);
END $$;

SELECT count(pg_temp.make_stage(t)) AS _ FROM unnest(ARRAY['court', 'judge', 'client', 'client_phone', 'lawyer',
    'lawyer_specialization', 'party', 'legal_case', 'case_assignment', 'case_party', 'case_note', 'hearing',
    'document', 'time_entry', 'invoice', 'payment', 'app_user']) AS t \gset

\copy stg_court                 FROM 'data/invalid_rows/court.csv'                 WITH (FORMAT csv, HEADER true)
\copy stg_judge                 FROM 'data/invalid_rows/judge.csv'                 WITH (FORMAT csv, HEADER true)
\copy stg_client                FROM 'data/invalid_rows/client.csv'                WITH (FORMAT csv, HEADER true)
\copy stg_client_phone          FROM 'data/invalid_rows/client_phone.csv'          WITH (FORMAT csv, HEADER true)
\copy stg_lawyer                FROM 'data/invalid_rows/lawyer.csv'                WITH (FORMAT csv, HEADER true)
\copy stg_lawyer_specialization FROM 'data/invalid_rows/lawyer_specialization.csv' WITH (FORMAT csv, HEADER true)
\copy stg_party                 FROM 'data/invalid_rows/party.csv'                 WITH (FORMAT csv, HEADER true)
\copy stg_legal_case            FROM 'data/invalid_rows/legal_case.csv'            WITH (FORMAT csv, HEADER true)
\copy stg_case_assignment       FROM 'data/invalid_rows/case_assignment.csv'       WITH (FORMAT csv, HEADER true)
\copy stg_case_party            FROM 'data/invalid_rows/case_party.csv'            WITH (FORMAT csv, HEADER true)
\copy stg_case_note             FROM 'data/invalid_rows/case_note.csv'             WITH (FORMAT csv, HEADER true)
\copy stg_hearing               FROM 'data/invalid_rows/hearing.csv'               WITH (FORMAT csv, HEADER true)
\copy stg_document              FROM 'data/invalid_rows/document.csv'              WITH (FORMAT csv, HEADER true)
\copy stg_time_entry            FROM 'data/invalid_rows/time_entry.csv'            WITH (FORMAT csv, HEADER true)
\copy stg_invoice               FROM 'data/invalid_rows/invoice.csv'               WITH (FORMAT csv, HEADER true)
\copy stg_payment               FROM 'data/invalid_rows/payment.csv'               WITH (FORMAT csv, HEADER true)
\copy stg_app_user              FROM 'data/invalid_rows/app_user.csv'              WITH (FORMAT csv, HEADER true)

DO $$
DECLARE t text; r record; cols text;
BEGIN
    PERFORM pg_temp.section('PART 1: data/invalid_rows/*.csv - each row inserted on its own (savepoint per row)');
    FOREACH t IN ARRAY ARRAY['court', 'judge', 'client', 'client_phone', 'lawyer', 'lawyer_specialization', 'party',
                             'legal_case', 'case_assignment', 'case_party', 'case_note', 'hearing', 'document',
                             'time_entry', 'invoice', 'payment', 'app_user'] LOOP
        SELECT string_agg(quote_ident(column_name), ', ' ORDER BY ordinal_position) INTO cols
        FROM information_schema.columns
        WHERE table_schema LIKE 'pg_temp%' AND table_name = 'stg_' || t AND column_name <> 'violation';
        FOR r IN EXECUTE format('SELECT to_jsonb(s) AS j FROM %I s', 'stg_' || t) LOOP
            PERFORM pg_temp.expect_error('1 invalid_rows',
                format('[%s] %s', t, r.j ->> 'violation'),
                format('INSERT INTO %I (%s) SELECT %s FROM jsonb_populate_record(NULL::%I, %L::jsonb)',
                       t, cols, cols, t, (r.j - 'violation')::text));
        END LOOP;
    END LOOP;
END $$;

-- =====================================================================================
-- PART 2 — procedures: happy path of one case + every input check
-- =====================================================================================
SELECT user_id AS admin_uid FROM app_user WHERE role = 'admin' ORDER BY user_id LIMIT 1 \gset
SELECT client_id AS demo_client FROM client WHERE client_type = 'Individual' AND reg_date <= '2026-10-01' ORDER BY client_id LIMIT 1 \gset
SELECT array_agg(lawyer_id ORDER BY lawyer_id) FILTER (WHERE has_civil) AS civil_ids,
       min(lawyer_id) FILTER (WHERE has_civil)                           AS civil_lawyer,
       max(lawyer_id) FILTER (WHERE has_civil)                           AS civil_lawyer2,
       min(lawyer_id) FILTER (WHERE NOT has_civil)                       AS noncivil_lawyer,
       max(lawyer_id) FILTER (WHERE NOT has_civil)                       AS outsider_lawyer
FROM (SELECT l.lawyer_id, EXISTS (SELECT 1 FROM lawyer_specialization s
                                  WHERE s.lawyer_id = l.lawyer_id AND s.specialization = 'Civil') AS has_civil
      FROM lawyer l) x \gset
SELECT min(judge_id) AS judge_ccc FROM judge WHERE court_id = (SELECT court_id FROM court WHERE court_type = 'City Civil Court' LIMIT 1) \gset
SELECT min(judge_id) AS judge_family FROM judge WHERE court_id = (SELECT court_id FROM court WHERE court_type = 'Family Court' LIMIT 1) \gset
SELECT court_id AS ccc FROM court WHERE court_type = 'City Civil Court' LIMIT 1 \gset
SELECT court_id AS magistrate FROM court WHERE court_type = 'Magistrate Court' LIMIT 1 \gset

SELECT pg_temp.section('PART 2: procedures - one case from filing to payment, with the checks that guard each step') AS _ \gset
SELECT pg_temp.act_as('admin', :admin_uid) AS _ \gset

-- 1.0 create_case
SELECT pg_temp.expect_error('2 procedures', 'create_case: Family case in a Magistrate Court',
    format('SELECT create_case(%s, %s, %L, %L, %L)', :demo_client, :magistrate, 'M.C. 1/2026', 'A vs B', 'Family'), 'cannot be filed') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'create_case: unknown client',
    format('SELECT create_case(%s, %s, %L, %L, %L)', 99999, :ccc, 'O.S. 1/2026', 'A vs B', 'Civil'), 'does not exist') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'create_case: filing date in the future',
    format('SELECT create_case(%s, %s, %L, %L, %L, %L, %L)', :demo_client, :ccc, 'O.S. 2/2026', 'A vs B', 'Civil', 'High', '2027-01-15'), 'future') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'create_case: duplicate court case number',
    format('SELECT create_case(%s, %s, (SELECT court_case_no FROM legal_case WHERE case_id = 1), %L, %L)', :demo_client, :ccc, 'A vs B', 'Civil'), 'already exists') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'create_case: new Civil suit in the City Civil Court',
    format('SELECT create_case(%s, %s, %L, %L, %L, %L, %L)', :demo_client, :ccc, 'O.S. 9999/2026',
           'Demo Client vs Demo Builders Pvt. Ltd.', 'Civil', 'High', '2026-10-01')) AS new_case \gset

-- 2.0 assign_lawyer_to_case
SELECT pg_temp.expect_error('2 procedures', 'assign: Associate before any Lead exists',
    format('SELECT assign_lawyer_to_case(%s, %s, %L, %L)', :new_case, :noncivil_lawyer, 'Associate', '2026-10-01'), 'no Lead') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'assign: Lead lawyer (Civil specialist)',
    format('SELECT assign_lawyer_to_case(%s, %s, %L, %L)', :new_case, :civil_lawyer, 'Lead', '2026-10-01')) AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'assign: a second Lead on the same case',
    format('SELECT assign_lawyer_to_case(%s, %s, %L, %L)', :new_case, :civil_lawyer2, 'Lead', '2026-10-02'), 'already has a Lead') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'assign: same lawyer twice',
    format('SELECT assign_lawyer_to_case(%s, %s, %L, %L)', :new_case, :civil_lawyer, 'Associate', '2026-10-02'), 'already assigned') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'assign: assignment dated before filing',
    format('SELECT assign_lawyer_to_case(%s, %s, %L, %L)', :new_case, :civil_lawyer2, 'Associate', '2026-09-01'), 'between the filing date') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'assign: Associate without Civil specialization (allowed, warns)',
    format('SELECT assign_lawyer_to_case(%s, %s, %L, %L)', :new_case, :noncivil_lawyer, 'Associate', '2026-10-05')) AS _ \gset

-- 3.0 schedule_hearing / record_hearing_outcome
SELECT pg_temp.expect_ok('2 procedures', 'schedule_hearing: first hearing on 2026-12-03',
    format('SELECT schedule_hearing(%s, %L, %L, %s)', :new_case, '2026-12-03', 'First Hearing', :judge_ccc)) AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'schedule_hearing: date before the previous hearing',
    format('SELECT schedule_hearing(%s, %L, %L, %s)', :new_case, '2026-12-02', 'Evidence', :judge_ccc), 'after the previous hearing') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'schedule_hearing: judge from another court',
    format('SELECT schedule_hearing(%s, %L, %L, %s)', :new_case, '2026-12-20', 'Evidence', :judge_family), 'sits at court') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'schedule_hearing: in the past',
    format('SELECT schedule_hearing(%s, %L, %L, %s)', :new_case, '2026-11-02', 'Evidence', :judge_ccc), 'in the past') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'record_hearing_outcome: hearing has not happened yet',
    format('SELECT record_hearing_outcome(%s, 1, %L)', :new_case, 'Adjourned'), 'in the future') AS _ \gset
SELECT pg_temp.travel('2026-12-03') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'record_hearing_outcome: hearing #1 Adjourned -> case status',
    format('SELECT record_hearing_outcome(%s, 1, %L)', :new_case, 'Adjourned')) AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'record_hearing_outcome: outcome recorded twice',
    format('SELECT record_hearing_outcome(%s, 1, %L)', :new_case, 'Order Reserved'), 'already recorded') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'schedule_hearing: hearing #2 on 2026-12-17 (auto-numbered)',
    format('SELECT schedule_hearing(%s, %L, %L, %s)', :new_case, '2026-12-17', 'Final Arguments', :judge_ccc)) AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'schedule_hearing updated next_date of hearing #1',
    format('SELECT next_date FROM hearing WHERE case_id = %s AND hearing_no = 1', :new_case)) AS _ \gset

-- 4.0 upload_document
SELECT pg_temp.expect_error('2 procedures', 'upload_document: FIR on a Civil case',
    format('SELECT upload_document(%s, %L, %L, %L, %L)', :new_case, 'FIR copy', 'FIR', 'pdf', 'FIRST INFORMATION REPORT ...'), 'cannot be attached') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'upload_document: empty text',
    format('SELECT upload_document(%s, %L, %L, %L, %L)', :new_case, 'Blank scan', 'Affidavit', 'pdf', '   '), 'empty') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'upload_document: Order without its hearing',
    format('SELECT upload_document(%s, %L, %L, %L, %L)', :new_case, 'Order', 'Order', 'pdf', 'ORDER ...'), 'existing hearing') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'upload_document: legal notice (text is full-text indexed)',
    format('SELECT upload_document(%s, %L, %L, %L, %L)', :new_case, 'Legal notice to Demo Builders', 'Legal Notice', 'pdf',
           'LEGAL NOTICE. You are called upon to pay Rs. 4,50,000 within 15 days, failing which my client will sue.')) AS new_doc \gset
SELECT pg_temp.expect_ok('2 procedures', 'full-text search finds it: search_vector @@ ''pay & sue''',
    format('SELECT doc_id FROM document WHERE search_vector @@ to_tsquery(''english'', %L) AND case_id = %s', 'pay & sue', :new_case)) AS _ \gset

-- notes and time entries
SELECT pg_temp.expect_error('2 procedures', 'add_case_note: author not assigned to the case',
    format('SELECT add_case_note(%s, %L, %L, %s)', :new_case, 'Strategy', 'Unauthorised note', :outsider_lawyer), 'not assigned') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'add_case_note by the Lead lawyer',
    format('SELECT add_case_note(%s, %L, %L, %s)', :new_case, 'Strategy', 'Seek early date for evidence; oppose adjournments.', :civil_lawyer)) AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'log_time_entry: 0.3 hours (not a multiple of 0.5)',
    format('SELECT log_time_entry(%s, 0.3, %L, %L, %s)', :new_case, 'Call', '2026-11-10', :civil_lawyer), 'steps of 0.5') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'log_time_entry: 25 hours in a day',
    format('SELECT log_time_entry(%s, 25, %L, %L, %s)', :new_case, 'Marathon', '2026-11-10', :civil_lawyer), 'between 0.5 and 24') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'log_time_entry: work before the lawyer was assigned',
    format('SELECT log_time_entry(%s, 2, %L, %L, %s)', :new_case, 'Early work', '2026-10-02', :noncivil_lawyer), 'before the lawyer was assigned') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'log_time_entry: Lead, 3.5 h drafting plaint',
    format('SELECT log_time_entry(%s, 3.5, %L, %L, %s)', :new_case, 'Drafting plaint and annexures', '2026-11-10', :civil_lawyer)) AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'log_time_entry: Associate, 2 h research',
    format('SELECT log_time_entry(%s, 2, %L, %L, %s)', :new_case, 'Research on injunctions', '2026-11-20', :noncivil_lawyer)) AS _ \gset

-- 7.0 billing
SELECT pg_temp.expect_error('2 procedures', 'calculate_billing_total: from > to',
    format('SELECT calculate_billing_total(%s, %L, %L)', :new_case, '2026-11-30', '2026-11-01'), 'Invalid billing period') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'calculate_billing_total for November 2026 (hours x hourly_rate)',
    format('SELECT calculate_billing_total(%s, %L, %L)', :new_case, '2026-11-01', '2026-11-30')) AS _ \gset
SELECT pg_temp.travel('2026-12-17') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'generate_invoice: period with no time entries',
    format('SELECT generate_invoice(%s, %L, %L)', :new_case, '2026-10-01', '2026-10-31'), 'No billable time') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'generate_invoice: period not over yet',
    format('SELECT generate_invoice(%s, %L, %L)', :new_case, '2026-12-01', '2026-12-31'), 'must end on or before') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'generate_invoice for November 2026 (subtotal + 18% GST)',
    format('SELECT generate_invoice(%s, %L, %L)', :new_case, '2026-11-01', '2026-11-30')) AS new_inv \gset
SELECT pg_temp.expect_ok('2 procedures', 'invoice amounts',
    format('SELECT format(%L, subtotal, gst_amount, total_amount, due_date, status) FROM invoice WHERE invoice_id = %s',
           'subtotal %s + GST %s = total %s, due %s, %s', :new_inv)) AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'generate_invoice: same period billed twice',
    format('SELECT generate_invoice(%s, %L, %L)', :new_case, '2026-11-15', '2026-11-30'), 'overlaps') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'record_payment: more than the invoice total',
    format('SELECT record_payment(%s, (SELECT total_amount + 1 FROM invoice WHERE invoice_id = %s), %L)', :new_inv, :new_inv, 'NEFT'), 'Overpayment') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'record_payment: dated before the invoice was issued',
    format('SELECT record_payment(%s, 100, %L, %L)', :new_inv, 'UPI', '2026-12-01'), 'between the issue date') AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'record_payment: negative amount',
    format('SELECT record_payment(%s, -500, %L)', :new_inv, 'UPI'), 'must be positive') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'record_payment: part payment Rs 10,000 by UPI',
    format('SELECT row(r.*)::text FROM record_payment(%s, 10000, %L) r', :new_inv, 'UPI')) AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'record_payment: balance by NEFT',
    format('SELECT row(r.*)::text FROM record_payment(%s, (SELECT total_amount - 10000 FROM invoice WHERE invoice_id = %s), %L) r', :new_inv, :new_inv, 'NEFT')) AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'record_payment: invoice already fully paid',
    format('SELECT record_payment(%s, 1, %L)', :new_inv, 'UPI'), 'fully paid') AS _ \gset

-- closing the case
SELECT pg_temp.expect_error('2 procedures', 'record_hearing_outcome: "Acquitted" on a Civil case',
    format('SELECT record_hearing_outcome(%s, 2, %L)', :new_case, 'Acquitted'), 'only valid for Criminal') AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'record_hearing_outcome: hearing #2 Decreed -> case Closed',
    format('SELECT record_hearing_outcome(%s, 2, %L)', :new_case, 'Decreed')) AS _ \gset
SELECT pg_temp.expect_ok('2 procedures', 'case row after the final outcome',
    format('SELECT format(%L, status, closing_date, duration_days) FROM v_case WHERE case_id = %s', 'status %s, closed %s, %s days', :new_case)) AS _ \gset
SELECT pg_temp.expect_error('2 procedures', 'schedule_hearing on a closed case',
    format('SELECT schedule_hearing(%s, %L, %L, %s)', :new_case, '2027-01-10', 'Arguments', :judge_ccc), 'closed') AS _ \gset

-- =====================================================================================
-- PART 3 — triggers
-- =====================================================================================
SELECT pg_temp.section('PART 3: triggers') AS _ \gset
SELECT pg_temp.expect_error('3 triggers', 'hearing date order: insert hearing #3 dated before hearing #2',
    format('INSERT INTO hearing (case_id, hearing_no, hearing_date, purpose, judge_id) VALUES (%s, 3, %L, %L, %s)',
           :new_case, '2026-12-10', 'Arguments', :judge_ccc), 'is not after hearing') AS _ \gset
SELECT pg_temp.expect_error('3 triggers', 'case note by a lawyer not on the case (direct INSERT)',
    format('INSERT INTO case_note (case_id, lawyer_id, note_type, content, created_on) VALUES (%s, %s, %L, %L, %L)',
           :new_case, :outsider_lawyer, 'Research', 'x', '2026-12-17'), 'not assigned') AS _ \gset
SELECT pg_temp.expect_error('3 triggers', 'time entry by a lawyer not on the case (direct INSERT)',
    format('INSERT INTO time_entry (case_id, lawyer_id, work_date, hours, description) VALUES (%s, %s, %L, 1, %L)',
           :new_case, :outsider_lawyer, '2026-12-17', 'x'), 'not assigned') AS _ \gset
SELECT pg_temp.expect_error('3 triggers', 'DELETE a case that has invoices',
    format('DELETE FROM legal_case WHERE case_id = %s', :new_case), 'cannot be deleted') AS _ \gset
SELECT pg_temp.expect_ok('3 triggers', 'audit trail: rows written for this case so far',
    format($q$SELECT string_agg(table_name || ' ' || operation || ' x' || n, ', ') FROM (
                SELECT table_name, operation, count(*) n FROM audit_log
                WHERE changed_by = '%s' AND changed_at = now() GROUP BY 1, 2 ORDER BY 1, 2) s$q$, :admin_uid)) AS _ \gset
SELECT pg_temp.expect_error('3 triggers', 'UPDATE audit_log',
    'UPDATE audit_log SET changed_by = ''intruder''', 'append-only') AS _ \gset
SELECT pg_temp.expect_error('3 triggers', 'DELETE FROM audit_log',
    'DELETE FROM audit_log', 'append-only') AS _ \gset
SELECT pg_temp.expect_error('3 triggers', 'TRUNCATE audit_log',
    'TRUNCATE audit_log', 'append-only') AS _ \gset
SELECT pg_temp.expect_ok('3 triggers', 'updated_at is refreshed on UPDATE (seeded case 1)',
    'UPDATE legal_case SET priority = priority WHERE case_id = 1 RETURNING format(''created_at %s -> updated_at %s'', to_char(created_at, ''HH24:MI:SS''), to_char(updated_at, ''HH24:MI:SS''))') AS _ \gset
SELECT invoice_id AS unpaid_inv FROM invoice i
WHERE NOT EXISTS (SELECT 1 FROM payment p WHERE p.invoice_id = i.invoice_id) ORDER BY invoice_id LIMIT 1 \gset
SELECT pg_temp.expect_ok('3 triggers', 'invoice status before a direct payment INSERT',
    format('SELECT status FROM invoice WHERE invoice_id = %s', :unpaid_inv)) AS _ \gset
SELECT pg_temp.expect_ok('3 triggers', 'payment INSERT refreshes invoice status',
    format($q$INSERT INTO payment (invoice_id, payment_no, amount, pay_date, mode)
              SELECT invoice_id, 1, 1000.00, issue_date, 'UPI' FROM invoice WHERE invoice_id = %s
              RETURNING 'inserted payment of Rs ' || amount$q$, :unpaid_inv)) AS _ \gset
SELECT pg_temp.expect_ok('3 triggers', 'invoice status after the payment (AFTER INSERT trigger)',
    format('SELECT status FROM invoice WHERE invoice_id = %s', :unpaid_inv)) AS _ \gset

-- =====================================================================================
-- Summary — fail loudly on anything unexpected
-- =====================================================================================
\set QUIET off
\echo
\echo '======== SUMMARY ========'
DO $$
DECLARE
    v_doc_id int := (SELECT min(doc_id) FROM document);
    v_vector vector := array_prepend(1::real, array_fill(0::real, ARRAY[383]))::vector;
BEGIN
    IF nlp_items_have('[{}]'::jsonb, '{text,kind}') IS DISTINCT FROM false
       OR nlp_iso_dates('[{"date":"2026-13-01"}]'::jsonb) IS DISTINCT FROM false THEN
        RAISE EXCEPTION 'NLP validation accepted malformed output';
    END IF;
    UPDATE document SET embedding = v_vector WHERE doc_id = v_doc_id;
    IF NOT EXISTS (SELECT 1 FROM document WHERE doc_id = v_doc_id AND embedding <=> v_vector = 0) THEN
        RAISE EXCEPTION 'Exact vector did not have zero cosine distance';
    END IF;
    BEGIN
        UPDATE document SET embedding = '[1,0]'::vector WHERE doc_id = v_doc_id;
        RAISE EXCEPTION 'Embedding with the wrong dimensions was accepted';
    EXCEPTION WHEN data_exception THEN
        RAISE NOTICE 'Search validation: wrong vector dimensions rejected';
    END;
    UPDATE document SET content_text = content_text || ' changed' WHERE doc_id = v_doc_id;
    IF EXISTS (SELECT 1 FROM document WHERE doc_id = v_doc_id AND embedding IS NOT NULL) THEN
        RAISE EXCEPTION 'Search embedding survived an edit to its source text';
    END IF;
    RAISE NOTICE 'NLP shape and date checks, cosine ranking and embedding invalidation passed';
END $$;

SELECT part, count(*) AS tests,
       count(*) FILTER (WHERE verdict = 'rejected') AS rejected_as_expected,
       count(*) FILTER (WHERE verdict = 'ok')       AS succeeded_as_expected,
       count(*) FILTER (WHERE verdict LIKE 'UNEXPECTED%') AS unexpected
FROM demo_result GROUP BY part ORDER BY part;

DO $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM demo_result WHERE verdict LIKE 'UNEXPECTED%';
    IF n > 0 THEN
        RAISE EXCEPTION 'VALIDATION DEMO FAILED: % unexpected result(s)', n;
    END IF;
    RAISE NOTICE 'VALIDATION DEMO PASSED: all % checks behaved as expected (rolling back - database unchanged)',
        (SELECT count(*) FROM demo_result);
END $$;
ROLLBACK;
