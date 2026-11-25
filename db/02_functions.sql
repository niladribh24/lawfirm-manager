-- =====================================================================================
-- 02_functions.sql — helper functions and business procedures (plpgsql)
-- Every business-rule violation raises ERRCODE 'P0001' with a readable MESSAGE and a HINT.
--
-- Security model (see 04_security.sql):
--   * the API connects as app_api and calls set_app_context(...) at the start of each
--     transaction; that sets app.role / app.user_id / app.lawyer_id / app.client_id
--     (transaction-local) and SET LOCAL ROLE role_<role>.
--   * most procedures are SECURITY INVOKER, so table privileges + Row-Level Security apply;
--   * generate_invoice and record_payment are SECURITY DEFINER (lawyers/clients have no
--     INSERT on invoice/payment) and perform their own authorisation checks.
-- =====================================================================================
SET client_min_messages = warning;

-- -------------------------------------------------------------------------------------
-- Session-context helpers
-- -------------------------------------------------------------------------------------
-- "Today" for all date rules. Defaults to current_date; the demo dataset pins it to its
-- reference date with  ALTER DATABASE ... SET app.today = '2026-11-30'  (scripts/load_data.sh).
CREATE FUNCTION app_today() RETURNS date
LANGUAGE sql STABLE AS $$
    SELECT coalesce(nullif(current_setting('app.today', true), '')::date, current_date)
$$;

-- Application role, but only if the current database role really is that group role
-- (or a superuser / owner). Prevents "app.role = admin" while running as role_client.
CREATE FUNCTION app_role() RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT r
    FROM (SELECT nullif(current_setting('app.role', true), '') AS r) s
    WHERE r IN ('admin', 'lawyer', 'client')
      AND pg_has_role(current_user, 'role_' || r, 'USAGE')
$$;

CREATE FUNCTION app_user_id() RETURNS int
LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.user_id', true), '')::int $$;

CREATE FUNCTION app_lawyer_id() RETURNS int
LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.lawyer_id', true), '')::int $$;

CREATE FUNCTION app_client_id() RETURNS int
LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.client_id', true), '')::int $$;

-- Uniform business-rule error
CREATE FUNCTION app_fail(p_message text, p_hint text DEFAULT NULL) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = p_message,
                          HINT = coalesce(p_hint, 'See docs/data_spec.md for the business rules.');
END $$;

-- Returns the caller's application role if it is one of p_roles, otherwise raises.
CREATE FUNCTION assert_role(VARIADIC p_roles text[]) RETURNS text
LANGUAGE plpgsql STABLE AS $$
DECLARE r text := app_role();
BEGIN
    IF r IS NULL THEN
        PERFORM app_fail('No application context is set for this transaction',
                         'The API must call set_app_context(role, user_id, lawyer_id, client_id) after BEGIN.');
    END IF;
    IF NOT r = ANY (p_roles) THEN
        PERFORM app_fail(format('Role "%s" is not allowed to perform this action', r),
                         format('Allowed roles: %s', array_to_string(p_roles, ', ')));
    END IF;
    RETURN r;
END $$;

-- -------------------------------------------------------------------------------------
-- Domain rules shared by procedures and triggers
-- -------------------------------------------------------------------------------------
CREATE FUNCTION allowed_court_types(p_case_type case_type) RETURNS court_type[]
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE p_case_type
        WHEN 'Civil'    THEN ARRAY['City Civil Court', 'District Court', 'High Court', 'Supreme Court']::court_type[]
        WHEN 'Property' THEN ARRAY['City Civil Court', 'District Court', 'High Court']::court_type[]
        WHEN 'Family'   THEN ARRAY['Family Court']::court_type[]
        WHEN 'Criminal' THEN ARRAY['Magistrate Court', 'District Court', 'High Court']::court_type[]
    END
$$;

CREATE FUNCTION doc_type_allowed(p_doc doc_type, p_case case_type) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE p_doc
        WHEN 'FIR'             THEN p_case = 'Criminal'
        WHEN 'Sale Deed'       THEN p_case = 'Property'
        WHEN 'Lease Agreement' THEN p_case = 'Property'
        WHEN 'Petition'        THEN p_case = 'Family'
        WHEN 'Contract'        THEN p_case = 'Civil'
        ELSE true
    END
$$;

CREATE FUNCTION is_final_outcome(p hearing_outcome) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT p IN ('Disposed', 'Dismissed', 'Decreed', 'Acquitted', 'Convicted')
$$;

-- -------------------------------------------------------------------------------------
-- Visibility helpers used by RLS policies.
-- _xxx functions are SECURITY DEFINER (owner bypasses RLS => no policy recursion);
-- the public wrappers are SECURITY INVOKER and first verify app_role() for the caller.
-- -------------------------------------------------------------------------------------
CREATE FUNCTION _case_readable(p_case_id int) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT CASE current_setting('app.role', true)
        WHEN 'admin'  THEN true
        WHEN 'lawyer' THEN EXISTS (SELECT 1 FROM case_assignment a
                                   WHERE a.case_id = p_case_id AND a.lawyer_id = app_lawyer_id())
        WHEN 'client' THEN EXISTS (SELECT 1 FROM legal_case c
                                   WHERE c.case_id = p_case_id AND c.client_id = app_client_id())
        ELSE false
    END
$$;

CREATE FUNCTION _case_writable(p_case_id int) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT CASE current_setting('app.role', true)
        WHEN 'admin'  THEN true
        WHEN 'lawyer' THEN EXISTS (SELECT 1 FROM case_assignment a
                                   WHERE a.case_id = p_case_id AND a.lawyer_id = app_lawyer_id())
        ELSE false
    END
$$;

CREATE FUNCTION _client_readable(p_client_id int) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT CASE current_setting('app.role', true)
        WHEN 'admin'  THEN true
        WHEN 'client' THEN p_client_id = app_client_id()
        WHEN 'lawyer' THEN EXISTS (SELECT 1 FROM legal_case c JOIN case_assignment a USING (case_id)
                                   WHERE c.client_id = p_client_id AND a.lawyer_id = app_lawyer_id())
        ELSE false
    END
$$;

CREATE FUNCTION _invoice_case(p_invoice_id int) RETURNS int
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT case_id FROM invoice WHERE invoice_id = p_invoice_id
$$;

CREATE FUNCTION _doc_case(p_doc_id int) RETURNS int
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT case_id FROM document WHERE doc_id = p_doc_id
$$;

CREATE FUNCTION _get_case(p_case_id int) RETURNS legal_case
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT * FROM legal_case WHERE case_id = p_case_id
$$;

CREATE FUNCTION _assigned_on(p_case_id int, p_lawyer_id int) RETURNS date
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT assigned_date FROM case_assignment WHERE case_id = p_case_id AND lawyer_id = p_lawyer_id
$$;

CREATE FUNCTION can_read_case(p_case_id int) RETURNS boolean
LANGUAGE sql STABLE AS $$ SELECT app_role() IS NOT NULL AND _case_readable(p_case_id) $$;

CREATE FUNCTION can_write_case(p_case_id int) RETURNS boolean
LANGUAGE sql STABLE AS $$ SELECT app_role() IN ('admin', 'lawyer') AND _case_writable(p_case_id) $$;

CREATE FUNCTION can_read_client(p_client_id int) RETURNS boolean
LANGUAGE sql STABLE AS $$ SELECT app_role() IS NOT NULL AND _client_readable(p_client_id) $$;

-- Loads a case for a write procedure: must exist and the caller must be admin or assigned.
CREATE FUNCTION _case_for_write(p_case_id int) RETURNS legal_case
LANGUAGE plpgsql STABLE AS $$
DECLARE c legal_case;
BEGIN
    c := _get_case(p_case_id);
    IF c.case_id IS NULL THEN
        PERFORM app_fail(format('Case %s does not exist', p_case_id), 'Check the case_id (see v_case).');
    END IF;
    IF NOT can_write_case(p_case_id) THEN
        PERFORM app_fail(format('You are not assigned to case %s (%s)', p_case_id, c.court_case_no),
                         'Only the case''s Lead/Associate lawyers or an admin may change it.');
    END IF;
    RETURN c;
END $$;

-- =====================================================================================
-- 1.0 Register client & create case
-- =====================================================================================
CREATE FUNCTION create_case(p_client_id int, p_court_id int, p_court_case_no text, p_title text,
                            p_case_type case_type, p_priority priority DEFAULT 'Medium',
                            p_filing_date date DEFAULT NULL) RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    v_client client;
    v_court  court;
    v_filing date := coalesce(p_filing_date, app_today());
    v_id     int;
BEGIN
    PERFORM assert_role('admin');
    IF p_court_case_no IS NULL OR btrim(p_court_case_no) = '' THEN
        PERFORM app_fail('Court case number is required', 'Use the number allotted by the registry, e.g. ''O.S. 1452/2024''.');
    END IF;
    IF p_title IS NULL OR btrim(p_title) = '' THEN
        PERFORM app_fail('Case title is required', 'Format: ''<Petitioner> vs <Respondent>''.');
    END IF;
    SELECT * INTO v_client FROM client WHERE client_id = p_client_id;
    IF NOT FOUND THEN
        PERFORM app_fail(format('Client %s does not exist', p_client_id), 'Register the client first (DFD process 1.0).');
    END IF;
    SELECT * INTO v_court FROM court WHERE court_id = p_court_id;
    IF NOT FOUND THEN
        PERFORM app_fail(format('Court %s does not exist', p_court_id), 'Pick a court_id from the court table.');
    END IF;
    IF NOT v_court.court_type = ANY (allowed_court_types(p_case_type)) THEN
        PERFORM app_fail(format('A %s case cannot be filed in a %s (%s)', p_case_type, v_court.court_type, v_court.court_name),
                         format('%s cases go to: %s', p_case_type, array_to_string(allowed_court_types(p_case_type), ', ')));
    END IF;
    IF v_filing > app_today() THEN
        PERFORM app_fail(format('Filing date %s is in the future', v_filing), format('Today is %s.', app_today()));
    END IF;
    IF v_filing < v_client.reg_date THEN
        PERFORM app_fail(format('Filing date %s is before the client registered (%s)', v_filing, v_client.reg_date),
                         'A case can only be opened for a registered client.');
    END IF;
    IF EXISTS (SELECT 1 FROM legal_case WHERE court_case_no = p_court_case_no) THEN
        PERFORM app_fail(format('Court case number %s already exists', p_court_case_no), 'Court case numbers are unique.');
    END IF;
    INSERT INTO legal_case (court_case_no, title, case_type, status, priority, filing_date, client_id, court_id)
    VALUES (p_court_case_no, p_title, p_case_type, 'Open', coalesce(p_priority, 'Medium'), v_filing, p_client_id, p_court_id)
    RETURNING case_id INTO v_id;
    RETURN v_id;
END $$;

-- =====================================================================================
-- 2.0 Assign lawyer
-- =====================================================================================
CREATE FUNCTION assign_lawyer_to_case(p_case_id int, p_lawyer_id int, p_role assignment_role DEFAULT 'Associate',
                                      p_assigned_date date DEFAULT NULL) RETURNS text
LANGUAGE plpgsql AS $$
DECLARE
    c        legal_case;
    v_lead   int;
    v_date   date := coalesce(p_assigned_date, app_today());
    v_role   assignment_role;
    v_name   text;
    v_msg    text := NULL;
BEGIN
    PERFORM assert_role('admin');
    c := _get_case(p_case_id);
    IF c.case_id IS NULL THEN
        PERFORM app_fail(format('Case %s does not exist', p_case_id), 'Check the case_id.');
    END IF;
    IF c.status = 'Closed' THEN
        PERFORM app_fail(format('Case %s is closed', c.court_case_no), 'Lawyers cannot be assigned to closed cases.');
    END IF;
    SELECT fname || ' ' || lname INTO v_name FROM lawyer WHERE lawyer_id = p_lawyer_id;
    IF NOT FOUND THEN
        PERFORM app_fail(format('Lawyer %s does not exist', p_lawyer_id), 'Check the lawyer_id (see v_lawyer).');
    END IF;
    SELECT role INTO v_role FROM case_assignment WHERE case_id = p_case_id AND lawyer_id = p_lawyer_id;
    IF FOUND THEN
        PERFORM app_fail(format('%s is already assigned to case %s as %s', v_name, c.court_case_no, v_role),
                         'A lawyer can hold only one role per case.');
    END IF;
    SELECT lawyer_id INTO v_lead FROM case_assignment WHERE case_id = p_case_id AND role = 'Lead';
    IF p_role = 'Lead' AND v_lead IS NOT NULL THEN
        PERFORM app_fail(format('Case %s already has a Lead lawyer (lawyer_id %s)', c.court_case_no, v_lead),
                         'Each case has exactly one Lead. Assign this lawyer as Associate, or remove the current Lead first.');
    END IF;
    IF p_role = 'Associate' AND v_lead IS NULL THEN
        PERFORM app_fail(format('Case %s has no Lead lawyer yet', c.court_case_no), 'Assign the Lead first.');
    END IF;
    IF v_date < c.filing_date OR v_date > app_today() THEN
        PERFORM app_fail(format('Assignment date %s must be between the filing date %s and today %s', v_date, c.filing_date, app_today()),
                         'assigned_date >= filing_date.');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM lawyer_specialization
                   WHERE lawyer_id = p_lawyer_id AND specialization::text = c.case_type::text) THEN
        v_msg := format('WARNING: %s has no %s specialization (has: %s)', v_name, c.case_type,
                        coalesce((SELECT string_agg(specialization::text, ', ') FROM lawyer_specialization
                                  WHERE lawyer_id = p_lawyer_id), 'none'));
        RAISE WARNING '%', v_msg USING HINT = 'Allowed, but consider a lawyer specialised in this case type.';
    END IF;
    INSERT INTO case_assignment (case_id, lawyer_id, role, assigned_date) VALUES (p_case_id, p_lawyer_id, p_role, v_date);
    RETURN coalesce(v_msg, format('OK: %s assigned to %s as %s', v_name, c.court_case_no, p_role));
END $$;

-- =====================================================================================
-- 3.0 Schedule & record hearings
-- =====================================================================================
CREATE FUNCTION schedule_hearing(p_case_id int, p_hearing_date date, p_purpose hearing_purpose, p_judge_id int)
RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    c         legal_case;
    v_last    hearing;
    v_jcourt  int;
    v_jname   text;
    v_no      int;
BEGIN
    PERFORM assert_role('admin', 'lawyer');
    c := _case_for_write(p_case_id);
    IF c.status = 'Closed' THEN
        PERFORM app_fail(format('Case %s is closed (on %s)', c.court_case_no, c.closing_date), 'No hearings can be scheduled on a closed case.');
    END IF;
    IF p_hearing_date IS NULL OR p_hearing_date <= c.filing_date THEN
        PERFORM app_fail(format('Hearing date %s must be after the filing date %s', p_hearing_date, c.filing_date),
                         'hearing_date > filing_date.');
    END IF;
    IF p_hearing_date < app_today() THEN
        PERFORM app_fail(format('Cannot schedule a hearing in the past (%s < today %s)', p_hearing_date, app_today()),
                         'Use record_hearing_outcome() for hearings that already took place.');
    END IF;
    PERFORM 1 FROM legal_case WHERE case_id = p_case_id FOR UPDATE;          -- serialise numbering per case
    SELECT * INTO v_last FROM hearing WHERE case_id = p_case_id ORDER BY hearing_no DESC LIMIT 1;
    IF FOUND AND p_hearing_date <= v_last.hearing_date THEN
        PERFORM app_fail(format('Hearing date %s must be after the previous hearing #%s on %s',
                                p_hearing_date, v_last.hearing_no, v_last.hearing_date),
                         'Hearings of a case are strictly increasing in date.');
    END IF;
    SELECT court_id, name INTO v_jcourt, v_jname FROM judge WHERE judge_id = p_judge_id;
    IF NOT FOUND THEN
        PERFORM app_fail(format('Judge %s does not exist', p_judge_id), 'Check the judge_id.');
    END IF;
    IF v_jcourt <> c.court_id THEN
        PERFORM app_fail(format('Judge %s sits at court %s, but case %s is listed at court %s', v_jname, v_jcourt, c.court_case_no, c.court_id),
                         format('Judges of court %s: %s', c.court_id,
                                (SELECT string_agg(judge_id || ' ' || name, ', ') FROM judge WHERE court_id = c.court_id)));
    END IF;
    v_no := coalesce(v_last.hearing_no, 0) + 1;
    INSERT INTO hearing (case_id, hearing_no, hearing_date, purpose, outcome, next_date, judge_id)
    VALUES (p_case_id, v_no, p_hearing_date, p_purpose, NULL, NULL, p_judge_id);
    IF v_no > 1 THEN
        UPDATE hearing SET next_date = p_hearing_date WHERE case_id = p_case_id AND hearing_no = v_no - 1;
    END IF;
    RETURN v_no;
END $$;

CREATE FUNCTION record_hearing_outcome(p_case_id int, p_hearing_no int, p_outcome hearing_outcome)
RETURNS case_status
LANGUAGE plpgsql AS $$
DECLARE
    c        legal_case;
    h        hearing;
    v_status case_status;
BEGIN
    PERFORM assert_role('admin', 'lawyer');
    c := _case_for_write(p_case_id);
    SELECT * INTO h FROM hearing WHERE case_id = p_case_id AND hearing_no = p_hearing_no FOR UPDATE;
    IF NOT FOUND THEN
        PERFORM app_fail(format('Hearing #%s of case %s does not exist', p_hearing_no, c.court_case_no), 'Schedule it first.');
    END IF;
    IF c.status = 'Closed' THEN
        PERFORM app_fail(format('Case %s is already closed', c.court_case_no), 'Outcomes cannot be recorded on closed cases.');
    END IF;
    IF h.hearing_date > app_today() THEN
        PERFORM app_fail(format('Hearing #%s is on %s, which is in the future', p_hearing_no, h.hearing_date),
                         'Outcomes can only be recorded on or after the hearing date.');
    END IF;
    IF h.outcome IS NOT NULL THEN
        PERFORM app_fail(format('Outcome of hearing #%s is already recorded as "%s"', p_hearing_no, h.outcome),
                         'Recorded outcomes are not overwritten; contact an admin to correct it.');
    END IF;
    IF p_outcome IN ('Acquitted', 'Convicted') AND c.case_type <> 'Criminal' THEN
        PERFORM app_fail(format('Outcome "%s" is only valid for Criminal cases (this is %s)', p_outcome, c.case_type),
                         'Use Decreed / Dismissed / Disposed.');
    END IF;
    IF p_outcome = 'Decreed' AND c.case_type = 'Criminal' THEN
        PERFORM app_fail('A criminal case cannot be "Decreed"', 'Use Acquitted / Convicted / Disposed / Dismissed.');
    END IF;
    IF is_final_outcome(p_outcome) AND EXISTS (SELECT 1 FROM hearing WHERE case_id = p_case_id AND hearing_no > p_hearing_no) THEN
        PERFORM app_fail(format('Cannot record final outcome "%s": later hearings are already scheduled', p_outcome),
                         'A final outcome must be recorded on the last hearing of the case.');
    END IF;

    UPDATE hearing SET outcome = p_outcome WHERE case_id = p_case_id AND hearing_no = p_hearing_no;
    IF is_final_outcome(p_outcome) THEN
        v_status := 'Closed';
        UPDATE legal_case SET status = 'Closed', closing_date = h.hearing_date WHERE case_id = p_case_id;
    ELSE
        v_status := CASE WHEN p_outcome = 'Adjourned' THEN 'Adjourned' ELSE 'In Progress' END;
        UPDATE legal_case SET status = v_status WHERE case_id = p_case_id;
    END IF;
    RETURN v_status;
END $$;

-- =====================================================================================
-- 4.0 Upload documents  (D6 metadata + D7 text; NLP status starts as Pending)
-- =====================================================================================
CREATE FUNCTION upload_document(p_case_id int, p_title text, p_doc_type doc_type, p_file_format file_format,
                                p_content_text text, p_file_name text DEFAULT NULL, p_hearing_no int DEFAULT NULL)
RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    c    legal_case;
    h    hearing;
    v_id int;
BEGIN
    PERFORM assert_role('admin', 'lawyer');
    c := _case_for_write(p_case_id);
    IF p_title IS NULL OR btrim(p_title) = '' THEN
        PERFORM app_fail('Document title is required', 'e.g. ''Order dated 2025-03-04 in O.S. 1452/2024''.');
    END IF;
    IF p_content_text IS NULL OR btrim(p_content_text) = '' THEN
        PERFORM app_fail('Document text is empty', 'Extract the text (OCR) before uploading; the NLP module analyses content_text.');
    END IF;
    IF NOT doc_type_allowed(p_doc_type, c.case_type) THEN
        PERFORM app_fail(format('A %s cannot be attached to a %s case', p_doc_type, c.case_type),
                         'FIR -> Criminal; Sale Deed / Lease Agreement -> Property; Petition -> Family; Contract -> Civil.');
    END IF;
    IF p_doc_type IN ('Order', 'Judgment') THEN
        SELECT * INTO h FROM hearing WHERE case_id = p_case_id AND hearing_no = p_hearing_no;
        IF NOT FOUND THEN
            PERFORM app_fail(format('%s must reference an existing hearing of case %s (got hearing_no %s)', p_doc_type, c.court_case_no, coalesce(p_hearing_no::text, 'none')),
                             'Pass p_hearing_no of the hearing that produced the order/judgment.');
        END IF;
        IF h.hearing_date > app_today() THEN
            PERFORM app_fail(format('Hearing #%s (%s) has not taken place yet', p_hearing_no, h.hearing_date),
                             'Orders are uploaded after the hearing.');
        END IF;
    ELSIF p_hearing_no IS NOT NULL THEN
        PERFORM app_fail(format('Only Orders and Judgments are linked to a hearing (got %s)', p_doc_type), 'Pass p_hearing_no => NULL.');
    END IF;
    v_id := nextval(pg_get_serial_sequence('public.document', 'doc_id'));
    INSERT INTO document (doc_id, case_id, hearing_no, title, doc_type, file_format, upload_date, file_path,
                          analysis_status, content_text, file_name, file_size_bytes)
    VALUES (v_id, p_case_id, p_hearing_no, p_title, p_doc_type, p_file_format, app_today(),
            format('documents/%s.txt', v_id), 'Pending', p_content_text,
            coalesce(p_file_name, format('%s.%s', v_id, p_file_format)), octet_length(p_content_text));
    RETURN v_id;
END $$;

-- =====================================================================================
-- Case notes & billable hours
-- =====================================================================================
-- Resolves "which lawyer": lawyers act as themselves, admins must name one.
CREATE FUNCTION _acting_lawyer(p_lawyer_id int) RETURNS int
LANGUAGE plpgsql STABLE AS $$
DECLARE r text := assert_role('admin', 'lawyer');
BEGIN
    IF r = 'lawyer' THEN
        IF p_lawyer_id IS NOT NULL AND p_lawyer_id <> app_lawyer_id() THEN
            PERFORM app_fail(format('Lawyer %s cannot act on behalf of lawyer %s', app_lawyer_id(), p_lawyer_id),
                             'Omit p_lawyer_id; it defaults to the logged-in lawyer.');
        END IF;
        RETURN app_lawyer_id();
    END IF;
    IF p_lawyer_id IS NULL THEN
        PERFORM app_fail('p_lawyer_id is required when an admin records work', 'Pass the lawyer who did the work.');
    END IF;
    RETURN p_lawyer_id;
END $$;

CREATE FUNCTION add_case_note(p_case_id int, p_note_type note_type, p_content text, p_lawyer_id int DEFAULT NULL)
RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    v_lawyer int := _acting_lawyer(p_lawyer_id);
    c        legal_case := _case_for_write(p_case_id);
    v_id     int;
BEGIN
    IF _assigned_on(p_case_id, v_lawyer) IS NULL THEN
        PERFORM app_fail(format('Lawyer %s is not assigned to case %s', v_lawyer, c.court_case_no),
                         'Only lawyers in case_assignment for this case may add notes.');
    END IF;
    IF p_content IS NULL OR btrim(p_content) = '' OR length(p_content) > 4000 THEN
        PERFORM app_fail('Note content must be 1-4000 characters', 'Write a short factual note.');
    END IF;
    INSERT INTO case_note (case_id, lawyer_id, note_type, content, created_on)
    VALUES (p_case_id, v_lawyer, p_note_type, p_content, app_today())
    RETURNING note_id INTO v_id;
    RETURN v_id;
END $$;

CREATE FUNCTION log_time_entry(p_case_id int, p_hours numeric, p_description text, p_work_date date DEFAULT NULL,
                               p_lawyer_id int DEFAULT NULL) RETURNS int
LANGUAGE plpgsql AS $$
DECLARE
    v_lawyer   int := _acting_lawyer(p_lawyer_id);
    c          legal_case := _case_for_write(p_case_id);
    v_date     date := coalesce(p_work_date, app_today());
    v_assigned date;
    v_id       int;
BEGIN
    v_assigned := _assigned_on(p_case_id, v_lawyer);
    IF v_assigned IS NULL THEN
        PERFORM app_fail(format('Lawyer %s is not assigned to case %s', v_lawyer, c.court_case_no),
                         'Billable hours can only be logged on your own cases.');
    END IF;
    IF p_hours IS NULL OR p_hours < 0.5 OR p_hours > 24 OR mod(p_hours * 2, 1) <> 0 THEN
        PERFORM app_fail(format('Hours must be between 0.5 and 24 in steps of 0.5 (got %s)', p_hours), 'e.g. 0.5, 1, 1.5, ... 24.');
    END IF;
    IF v_date > app_today() THEN
        PERFORM app_fail(format('Work date %s is in the future', v_date), 'Log time after the work is done.');
    END IF;
    IF v_date < v_assigned THEN
        PERFORM app_fail(format('Work date %s is before the lawyer was assigned to the case (%s)', v_date, v_assigned),
                         'work_date >= assigned_date.');
    END IF;
    IF c.closing_date IS NOT NULL AND v_date > c.closing_date THEN
        PERFORM app_fail(format('Case %s closed on %s; work dated %s cannot be billed', c.court_case_no, c.closing_date, v_date),
                         'Log time only up to the closing date.');
    END IF;
    IF p_description IS NULL OR btrim(p_description) = '' THEN
        PERFORM app_fail('Description is required', 'Describe the billable work, e.g. ''Drafting written statement''.');
    END IF;
    INSERT INTO time_entry (case_id, lawyer_id, work_date, hours, description)
    VALUES (p_case_id, v_lawyer, v_date, p_hours, p_description)
    RETURNING entry_id INTO v_id;
    RETURN v_id;
END $$;

-- =====================================================================================
-- 7.0 Billing & payments
-- =====================================================================================
-- SECURITY INVOKER: a lawyer only sums time entries RLS lets them see.
CREATE FUNCTION calculate_billing_total(p_case_id int, p_from date, p_to date) RETURNS numeric
LANGUAGE plpgsql STABLE AS $$
DECLARE v numeric(12,2);
BEGIN
    PERFORM assert_role('admin', 'lawyer');
    IF p_from IS NULL OR p_to IS NULL OR p_from > p_to THEN
        PERFORM app_fail(format('Invalid billing period %s .. %s', p_from, p_to), 'p_from must be on or before p_to.');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM legal_case WHERE case_id = p_case_id) THEN
        PERFORM app_fail(format('Case %s not found or not accessible', p_case_id), 'Check the case_id and your assignment.');
    END IF;
    SELECT coalesce(sum(t.hours * l.hourly_rate), 0) INTO v
    FROM time_entry t JOIN lawyer l USING (lawyer_id)
    WHERE t.case_id = p_case_id AND t.work_date BETWEEN p_from AND p_to;
    RETURN v;
END $$;

-- Recomputes invoice.status from its payments (Paid / Partially Paid / Overdue / Unpaid).
CREATE FUNCTION refresh_invoice_status(p_invoice_id int) RETURNS invoice_status
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    i      invoice;
    v_paid numeric(12,2);
    v_new  invoice_status;
BEGIN
    SELECT * INTO i FROM invoice WHERE invoice_id = p_invoice_id;
    IF NOT FOUND THEN RETURN NULL; END IF;
    SELECT coalesce(sum(amount), 0) INTO v_paid FROM payment WHERE invoice_id = p_invoice_id;
    v_new := CASE
        WHEN v_paid >= i.total_amount  THEN 'Paid'
        WHEN v_paid > 0                THEN 'Partially Paid'
        WHEN i.due_date < app_today()  THEN 'Overdue'
        ELSE 'Unpaid' END;
    IF v_new IS DISTINCT FROM i.status THEN
        UPDATE invoice SET status = v_new WHERE invoice_id = p_invoice_id;
    END IF;
    RETURN v_new;
END $$;

-- Nightly job: flips Unpaid -> Overdue once due_date has passed. Returns rows changed.
CREATE FUNCTION refresh_all_invoice_statuses() RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE r record; n int := 0; s invoice_status;
BEGIN
    PERFORM assert_role('admin');
    FOR r IN SELECT invoice_id, status FROM invoice LOOP
        s := refresh_invoice_status(r.invoice_id);
        IF s IS DISTINCT FROM r.status THEN n := n + 1; END IF;
    END LOOP;
    RETURN n;
END $$;

CREATE FUNCTION generate_invoice(p_case_id int, p_period_start date, p_period_end date) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    r       text := assert_role('admin', 'lawyer');
    c       legal_case;
    v_clash invoice;
    v_sub   numeric(12,2);
    v_gst   numeric(12,2);
    v_id    int;
BEGIN
    SELECT * INTO c FROM legal_case WHERE case_id = p_case_id FOR UPDATE;
    IF NOT FOUND THEN
        PERFORM app_fail(format('Case %s does not exist', p_case_id), 'Check the case_id.');
    END IF;
    IF r = 'lawyer' AND NOT EXISTS (SELECT 1 FROM case_assignment WHERE case_id = p_case_id
                                    AND lawyer_id = app_lawyer_id() AND role = 'Lead') THEN
        PERFORM app_fail(format('Only the Lead lawyer of case %s or an admin can raise invoices', c.court_case_no),
                         'Ask the Lead lawyer or the Firm Admin.');
    END IF;
    IF p_period_start IS NULL OR p_period_end IS NULL OR p_period_start > p_period_end THEN
        PERFORM app_fail(format('Invalid billing period %s .. %s', p_period_start, p_period_end), 'period_start <= period_end.');
    END IF;
    IF p_period_end > app_today() THEN
        PERFORM app_fail(format('Billing period must end on or before the invoice date (period ends %s, today %s)', p_period_end, app_today()),
                         'Invoice a period only once it is over (today''s work may be included).');
    END IF;
    SELECT * INTO v_clash FROM invoice
    WHERE case_id = p_case_id AND daterange(period_start, period_end, '[]') && daterange(p_period_start, p_period_end, '[]')
    LIMIT 1;
    IF FOUND THEN
        PERFORM app_fail(format('Period %s .. %s overlaps invoice #%s (%s .. %s) of case %s', p_period_start, p_period_end,
                                v_clash.invoice_id, v_clash.period_start, v_clash.period_end, c.court_case_no),
                         'Each day of work is billed exactly once.');
    END IF;
    v_sub := calculate_billing_total(p_case_id, p_period_start, p_period_end);
    IF v_sub <= 0 THEN
        PERFORM app_fail(format('No billable time entries for case %s between %s and %s', c.court_case_no, p_period_start, p_period_end),
                         'Log time with log_time_entry() first.');
    END IF;
    v_gst := round(v_sub * 0.18, 2);
    INSERT INTO invoice (case_id, client_id, period_start, period_end, issue_date, due_date, subtotal, gst_amount, total_amount, status)
    VALUES (p_case_id, c.client_id, p_period_start, p_period_end, app_today(), app_today() + 30, v_sub, v_gst, v_sub + v_gst, 'Unpaid')
    RETURNING invoice_id INTO v_id;
    RETURN v_id;
END $$;

CREATE FUNCTION record_payment(p_invoice_id int, p_amount numeric, p_mode payment_mode, p_pay_date date DEFAULT NULL)
RETURNS TABLE (payment_no int, status invoice_status, outstanding numeric)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
#variable_conflict use_column
DECLARE
    r      text := assert_role('admin', 'client');
    i      invoice;
    v_date date := coalesce(p_pay_date, app_today());
    v_paid numeric(12,2);
    v_no   int;
    v_st   invoice_status;
BEGIN
    SELECT * INTO i FROM invoice WHERE invoice.invoice_id = p_invoice_id FOR UPDATE;   -- row lock: no concurrent overpayment
    IF NOT FOUND OR (r = 'client' AND i.client_id IS DISTINCT FROM app_client_id()) THEN
        PERFORM app_fail(format('Invoice %s not found', p_invoice_id), 'Check the invoice number on your bill.');
    END IF;
    IF p_amount IS NULL OR p_amount <= 0 THEN
        PERFORM app_fail(format('Payment amount must be positive (got %s)', p_amount), 'Enter the amount actually received.');
    END IF;
    IF v_date < i.issue_date OR v_date > app_today() THEN
        PERFORM app_fail(format('Payment date %s must be between the issue date %s and today %s', v_date, i.issue_date, app_today()),
                         'pay_date >= issue_date.');
    END IF;
    SELECT coalesce(sum(amount), 0) INTO v_paid FROM payment WHERE payment.invoice_id = p_invoice_id;
    IF v_paid >= i.total_amount THEN
        PERFORM app_fail(format('Invoice %s is already fully paid', p_invoice_id), 'No further payment is due.');
    END IF;
    IF v_paid + p_amount > i.total_amount THEN
        PERFORM app_fail(format('Overpayment rejected: Rs %s exceeds the outstanding balance of Rs %s on invoice %s',
                                p_amount, i.total_amount - v_paid, p_invoice_id),
                         'Record at most the outstanding amount.');
    END IF;
    IF p_mode = 'Cash' AND p_amount >= 200000 THEN
        PERFORM app_fail('Cash receipts of Rs 2,00,000 or more are not allowed (Income-tax Act, s. 269ST)', 'Use NEFT, UPI or cheque.');
    END IF;
    SELECT coalesce(max(p.payment_no), 0) + 1 INTO v_no FROM payment p WHERE p.invoice_id = p_invoice_id;
    INSERT INTO payment (invoice_id, payment_no, amount, pay_date, mode) VALUES (p_invoice_id, v_no, p_amount, v_date, p_mode);
    v_st := refresh_invoice_status(p_invoice_id);
    RETURN QUERY SELECT v_no, v_st, i.total_amount - v_paid - p_amount;
END $$;
