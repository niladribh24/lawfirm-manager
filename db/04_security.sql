-- =====================================================================================
-- 04_security.sql — roles, privileges, Row-Level Security, set_app_context()
--
--   role_admin / role_lawyer / role_client : NOLOGIN group roles holding privileges
--   app_api                                : the API's only login. Not owner, NOBYPASSRLS.
--                                            Member of the group roles WITH INHERIT FALSE, so it
--                                            has NO table privileges until set_app_context()
--                                            does SET LOCAL ROLE role_<role> for the transaction.
-- Password comes from the APP_DB_PASSWORD environment variable (psql \getenv).
-- Re-runnable: roles are cluster-wide, so they are created only if missing.
-- =====================================================================================
SET client_min_messages = warning;

\getenv app_pw APP_DB_PASSWORD
\if :{?app_pw}
\else
    \echo 'WARNING: APP_DB_PASSWORD is not set - using the development default password for app_api'
    \set app_pw 'app_api_dev_password'
\endif

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_admin')  THEN CREATE ROLE role_admin  NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_lawyer') THEN CREATE ROLE role_lawyer NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'role_client') THEN CREATE ROLE role_client NOLOGIN; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_api')     THEN CREATE ROLE app_api LOGIN; END IF;
END $$;

ALTER ROLE app_api WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT
    CONNECTION LIMIT 50 PASSWORD :'app_pw';

-- PG16 role-membership options: no automatic inheritance, but SET ROLE is allowed
GRANT role_admin  TO app_api WITH INHERIT FALSE, SET TRUE;
GRANT role_lawyer TO app_api WITH INHERIT FALSE, SET TRUE;
GRANT role_client TO app_api WITH INHERIT FALSE, SET TRUE;

-- -------------------------------------------------------------------------------------
-- Lock down defaults
-- -------------------------------------------------------------------------------------
DO $$
BEGIN
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO app_api', current_database());
END $$;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app_api, role_admin, role_lawyer, role_client;
REVOKE ALL ON ALL TABLES    IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- -------------------------------------------------------------------------------------
-- set_app_context(role, user_id, lawyer_id, client_id)
-- Must be the first statement after BEGIN. Settings are transaction-local (set_config(..., true)).
-- -------------------------------------------------------------------------------------
CREATE FUNCTION _verify_app_user(p_user_id int, p_role text, p_lawyer_id int, p_client_id int) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT EXISTS (SELECT 1 FROM app_user
                   WHERE user_id = p_user_id AND role::text = p_role
                     AND lawyer_id IS NOT DISTINCT FROM p_lawyer_id
                     AND client_id IS NOT DISTINCT FROM p_client_id
                     AND is_active)
$$;

CREATE FUNCTION set_app_context(p_role text, p_user_id int, p_lawyer_id int DEFAULT NULL, p_client_id int DEFAULT NULL)
RETURNS text
LANGUAGE plpgsql AS $$
BEGIN
    IF p_role IS NULL OR p_role NOT IN ('admin', 'lawyer', 'client') THEN
        PERFORM app_fail(format('Unknown application role "%s"', p_role), 'Use admin, lawyer or client.');
    END IF;
    IF (p_role = 'admin'  AND (p_lawyer_id IS NOT NULL OR p_client_id IS NOT NULL)) OR
       (p_role = 'lawyer' AND (p_lawyer_id IS NULL OR p_client_id IS NOT NULL)) OR
       (p_role = 'client' AND (p_client_id IS NULL OR p_lawyer_id IS NOT NULL)) THEN
        PERFORM app_fail(format('Inconsistent context: role=%s lawyer_id=%s client_id=%s', p_role, p_lawyer_id, p_client_id),
                         'admin: no ids; lawyer: lawyer_id only; client: client_id only.');
    END IF;
    IF NOT _verify_app_user(p_user_id, p_role, p_lawyer_id, p_client_id) THEN
        PERFORM app_fail(format('No app_user %s with role %s (lawyer_id %s, client_id %s)', p_user_id, p_role,
                                coalesce(p_lawyer_id::text, 'none'), coalesce(p_client_id::text, 'none')),
                         'The context must match an existing, active app_user row.');
    END IF;
    PERFORM set_config('app.role',      p_role,                         true);
    PERFORM set_config('app.user_id',   p_user_id::text,                true);
    PERFORM set_config('app.lawyer_id', coalesce(p_lawyer_id::text, ''), true);
    PERFORM set_config('app.client_id', coalesce(p_client_id::text, ''), true);
    PERFORM set_config('role', 'role_' || p_role, true);               -- = SET LOCAL ROLE role_<role>
    RETURN format('context set: role=%s user_id=%s lawyer_id=%s client_id=%s (db role %s)',
                  p_role, p_user_id, coalesce(p_lawyer_id::text, '-'), coalesce(p_client_id::text, '-'), 'role_' || p_role);
END $$;

-- -------------------------------------------------------------------------------------
-- Login lookup for the API. app_api has no table access before set_app_context(), and the
-- context cannot be set before we know who the user is - so POST /auth/login fetches exactly
-- one user's hash through this narrow SECURITY DEFINER function (bcrypt is verified in the API).
-- -------------------------------------------------------------------------------------
CREATE FUNCTION api_auth_lookup(p_username text)
RETURNS TABLE (user_id int, username text, password_hash text, role text, lawyer_id int, client_id int, is_active boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT u.user_id, u.username::text, u.password_hash::text, u.role::text, u.lawyer_id, u.client_id, u.is_active
    FROM app_user u WHERE u.username = lower(p_username)
$$;

-- -------------------------------------------------------------------------------------
-- Accounts. Passwords are hashed with bcrypt in the API; only hashes reach the database.
-- All functions are SECURITY DEFINER with a fixed search_path, so app_api / role_admin need
-- no INSERT/UPDATE privilege on app_user, and every change is audited by the triggers.
-- -------------------------------------------------------------------------------------
CREATE FUNCTION _check_username(p_username text) RETURNS void
LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    IF p_username IS NULL OR p_username !~ '^[a-z0-9][a-z0-9._-]{2,59}$' THEN
        PERFORM app_fail(format('Invalid username "%s"', p_username),
                         '3-60 characters: lower-case letters, digits, dot, underscore or hyphen.');
    END IF;
END $$;

-- Public self-registration: ALWAYS creates a 'client' account (never lawyer/admin).
CREATE FUNCTION register_client(p_username text, p_password_hash text, p_client_type client_type, p_fname text,
                                p_lname text, p_email text, p_phone text, p_street text, p_city text, p_pincode text)
RETURNS TABLE (user_id int, client_id int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
#variable_conflict use_column
DECLARE
    v_client int;
    v_user   int;
BEGIN
    PERFORM _check_username(p_username);
    PERFORM set_config('app.user_id', 'self-signup', true);        -- recorded as audit_log.changed_by
    INSERT INTO client (fname, lname, email, client_type, street, city, pincode, reg_date)
    VALUES (btrim(p_fname), nullif(btrim(coalesce(p_lname, '')), ''), lower(btrim(p_email)), p_client_type,
            btrim(p_street), btrim(p_city), p_pincode, app_today())
    RETURNING client.client_id INTO v_client;
    INSERT INTO client_phone (client_id, phone) VALUES (v_client, p_phone);
    INSERT INTO app_user (username, password_hash, role, client_id)
    VALUES (p_username, p_password_hash, 'client', v_client)
    RETURNING app_user.user_id INTO v_user;
    RETURN QUERY SELECT v_user, v_client;
END $$;

-- Admin: create a lawyer (lawyer row + specializations + login) in one call
CREATE FUNCTION admin_create_lawyer(p_username text, p_password_hash text, p_bar_id text, p_fname text, p_lname text,
                                    p_email text, p_phone text, p_enrollment_date date, p_hourly_rate numeric,
                                    p_supervisor_id int, p_specializations specialization[])
RETURNS TABLE (user_id int, lawyer_id int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
#variable_conflict use_column
DECLARE
    v_lawyer int;
    v_user   int;
BEGIN
    PERFORM assert_role('admin');
    PERFORM _check_username(p_username);
    IF p_specializations IS NULL OR cardinality(p_specializations) NOT BETWEEN 1 AND 3 THEN
        PERFORM app_fail('A lawyer needs 1 to 3 specializations', 'Choose from Civil, Criminal, Property, Family, Corporate.');
    END IF;
    IF p_enrollment_date > app_today() THEN
        PERFORM app_fail(format('Enrollment date %s is in the future', p_enrollment_date), format('Today is %s.', app_today()));
    END IF;
    INSERT INTO lawyer (bar_id, fname, lname, email, phone, enrollment_date, hourly_rate, supervisor_id)
    VALUES (upper(btrim(p_bar_id)), btrim(p_fname), btrim(p_lname), lower(btrim(p_email)), p_phone, p_enrollment_date,
            p_hourly_rate, p_supervisor_id)
    RETURNING lawyer.lawyer_id INTO v_lawyer;
    INSERT INTO lawyer_specialization (lawyer_id, specialization)
    SELECT DISTINCT v_lawyer, s FROM unnest(p_specializations) AS s;
    INSERT INTO app_user (username, password_hash, role, lawyer_id)
    VALUES (p_username, p_password_hash, 'lawyer', v_lawyer)
    RETURNING app_user.user_id INTO v_user;
    RETURN QUERY SELECT v_user, v_lawyer;
END $$;

-- Admin: create another admin login
CREATE FUNCTION admin_create_admin(p_username text, p_password_hash text) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE v_user int;
BEGIN
    PERFORM assert_role('admin');
    PERFORM _check_username(p_username);
    INSERT INTO app_user (username, password_hash, role) VALUES (p_username, p_password_hash, 'admin')
    RETURNING user_id INTO v_user;
    RETURN v_user;
END $$;

CREATE FUNCTION admin_reset_password(p_user_id int, p_password_hash text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM assert_role('admin');
    UPDATE app_user SET password_hash = p_password_hash WHERE user_id = p_user_id;
    IF NOT FOUND THEN
        PERFORM app_fail(format('User %s does not exist', p_user_id), 'Check the user id.');
    END IF;
END $$;

CREATE FUNCTION admin_set_user_active(p_user_id int, p_active boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE u app_user;
BEGIN
    PERFORM assert_role('admin');
    SELECT * INTO u FROM app_user WHERE user_id = p_user_id FOR UPDATE;
    IF NOT FOUND THEN
        PERFORM app_fail(format('User %s does not exist', p_user_id), 'Check the user id.');
    END IF;
    IF NOT p_active AND p_user_id = app_user_id() THEN
        PERFORM app_fail('You cannot disable your own account', 'Ask another admin to do it.');
    END IF;
    IF NOT p_active AND u.role = 'admin'
       AND NOT EXISTS (SELECT 1 FROM app_user a WHERE a.role = 'admin' AND a.is_active AND a.user_id <> p_user_id) THEN
        PERFORM app_fail('Cannot disable the last active admin', 'Create or enable another admin first.');
    END IF;
    UPDATE app_user SET is_active = p_active WHERE user_id = p_user_id;
    RETURN p_active;
END $$;

-- -------------------------------------------------------------------------------------
-- Table privileges (minimum per group role)
-- -------------------------------------------------------------------------------------
-- Admin: full DML everywhere except the audit log (read-only; rows come from triggers)
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO role_admin;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON audit_log FROM role_admin;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO role_admin;

-- Lawyer: read the practice data, write case work, never delete, never see password hashes
GRANT SELECT ON court, judge, client, client_phone, lawyer, lawyer_specialization, party,
                legal_case, case_assignment, case_party, case_note, hearing, document, nlp_analysis,
                time_entry, invoice, payment TO role_lawyer;
GRANT SELECT (user_id, username, role, lawyer_id, client_id, created_at, updated_at) ON app_user TO role_lawyer;
GRANT INSERT, UPDATE ON case_note, time_entry, hearing, document, case_party TO role_lawyer;
GRANT UPDATE (status, priority, closing_date) ON legal_case TO role_lawyer;
GRANT USAGE ON SEQUENCE case_note_note_id_seq, time_entry_entry_id_seq, document_doc_id_seq TO role_lawyer;

-- Client: read-only, own data only (RLS); no notes, no time entries, no users, no audit
GRANT SELECT ON court, judge, lawyer, lawyer_specialization, client, client_phone, party,
                legal_case, case_assignment, case_party, hearing, document, nlp_analysis,
                invoice, payment TO role_client;

-- Invoices and payments are written ONLY through SECURITY DEFINER procedures
REVOKE INSERT, UPDATE, DELETE ON invoice, payment FROM role_lawyer, role_client;

-- -------------------------------------------------------------------------------------
-- Function privileges
-- -------------------------------------------------------------------------------------
GRANT EXECUTE ON FUNCTION set_app_context(text, int, int, int), _verify_app_user(int, text, int, int),
                          app_fail(text, text)
    TO app_api, role_admin, role_lawyer, role_client;
GRANT EXECUTE ON FUNCTION api_auth_lookup(text), app_today() TO app_api;   -- login + /health only
-- public sign-up: callable by the API login only, before any user context exists
GRANT EXECUTE ON FUNCTION register_client(text, text, client_type, text, text, text, text, text, text, text),
                          _check_username(text) TO app_api;
GRANT EXECUTE ON FUNCTION admin_create_lawyer(text, text, text, text, text, text, text, date, numeric, int, specialization[]),
                          admin_create_admin(text, text), admin_reset_password(int, text),
                          admin_set_user_active(int, boolean), _check_username(text)
    TO role_admin;
-- helpers evaluated inside RLS policies / views / procedures run as the caller
GRANT EXECUTE ON FUNCTION app_today(), app_role(), app_user_id(), app_lawyer_id(), app_client_id(),
    app_fail(text, text), assert_role(text[]), allowed_court_types(case_type), doc_type_allowed(doc_type, case_type),
    is_final_outcome(hearing_outcome), can_read_case(int), can_write_case(int), can_read_client(int),
    _case_readable(int), _case_writable(int), _client_readable(int), _invoice_case(int), _doc_case(int),
    _get_case(int), _assigned_on(int, int), _case_for_write(int), _acting_lawyer(int)
    TO role_admin, role_lawyer, role_client;

GRANT EXECUTE ON FUNCTION create_case(int, int, text, text, case_type, priority, date),
                          assign_lawyer_to_case(int, int, assignment_role, date),
                          refresh_all_invoice_statuses()
    TO role_admin;
GRANT EXECUTE ON FUNCTION schedule_hearing(int, date, hearing_purpose, int),
                          record_hearing_outcome(int, int, hearing_outcome),
                          upload_document(int, text, doc_type, file_format, text, text, int),
                          add_case_note(int, note_type, text, int),
                          log_time_entry(int, numeric, text, date, int),
                          calculate_billing_total(int, date, date),
                          generate_invoice(int, date, date)
    TO role_admin, role_lawyer;
GRANT EXECUTE ON FUNCTION record_payment(int, numeric, payment_mode, date) TO role_admin, role_client;
GRANT EXECUTE ON FUNCTION refresh_invoice_status(int) TO role_admin;

-- -------------------------------------------------------------------------------------
-- Row-Level Security (ENABLE + FORCE: applies to the table owner too; superusers bypass)
-- -------------------------------------------------------------------------------------
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['legal_case', 'case_assignment', 'hearing', 'document', 'case_note', 'time_entry',
                             'invoice', 'payment', 'client', 'nlp_analysis',
                             -- additionally protected (they would otherwise leak other clients' data):
                             'client_phone', 'case_party', 'party'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    END LOOP;
END $$;

-- legal_case: admin all; lawyer = assigned cases; client = own cases
CREATE POLICY case_select ON legal_case FOR SELECT USING (can_read_case(case_id));
CREATE POLICY case_insert ON legal_case FOR INSERT WITH CHECK (app_role() = 'admin');
CREATE POLICY case_update ON legal_case FOR UPDATE USING (can_write_case(case_id)) WITH CHECK (can_write_case(case_id));
CREATE POLICY case_delete ON legal_case FOR DELETE USING (app_role() = 'admin');

-- case_assignment: visible with the case; only admins change staffing
CREATE POLICY assignment_select ON case_assignment FOR SELECT USING (can_read_case(case_id));
CREATE POLICY assignment_write  ON case_assignment FOR ALL USING (app_role() = 'admin') WITH CHECK (app_role() = 'admin');

-- hearing, document, case_party: read with the case, written by the case's lawyers / admin
CREATE POLICY hearing_select ON hearing FOR SELECT USING (can_read_case(case_id));
CREATE POLICY hearing_insert ON hearing FOR INSERT WITH CHECK (can_write_case(case_id));
CREATE POLICY hearing_update ON hearing FOR UPDATE USING (can_write_case(case_id)) WITH CHECK (can_write_case(case_id));
CREATE POLICY hearing_delete ON hearing FOR DELETE USING (app_role() = 'admin');

CREATE POLICY document_select ON document FOR SELECT USING (can_read_case(case_id));
CREATE POLICY document_insert ON document FOR INSERT WITH CHECK (can_write_case(case_id));
CREATE POLICY document_update ON document FOR UPDATE USING (can_write_case(case_id)) WITH CHECK (can_write_case(case_id));
CREATE POLICY document_delete ON document FOR DELETE USING (app_role() = 'admin');

CREATE POLICY case_party_select ON case_party FOR SELECT USING (can_read_case(case_id));
CREATE POLICY case_party_insert ON case_party FOR INSERT WITH CHECK (can_write_case(case_id));
CREATE POLICY case_party_update ON case_party FOR UPDATE USING (can_write_case(case_id)) WITH CHECK (can_write_case(case_id));
CREATE POLICY case_party_delete ON case_party FOR DELETE USING (app_role() = 'admin');

-- case_note, time_entry: internal work product - never visible to clients
CREATE POLICY note_select ON case_note FOR SELECT USING (can_write_case(case_id));
CREATE POLICY note_insert ON case_note FOR INSERT WITH CHECK (can_write_case(case_id));
CREATE POLICY note_update ON case_note FOR UPDATE USING (can_write_case(case_id)) WITH CHECK (can_write_case(case_id));
CREATE POLICY note_delete ON case_note FOR DELETE USING (app_role() = 'admin');

CREATE POLICY time_select ON time_entry FOR SELECT USING (can_write_case(case_id));
CREATE POLICY time_insert ON time_entry FOR INSERT WITH CHECK (can_write_case(case_id));
CREATE POLICY time_update ON time_entry FOR UPDATE USING (can_write_case(case_id)) WITH CHECK (can_write_case(case_id));
CREATE POLICY time_delete ON time_entry FOR DELETE USING (app_role() = 'admin');

-- invoice / payment: read with the case; direct writes only by admins (procedures are SECURITY DEFINER)
CREATE POLICY invoice_select ON invoice FOR SELECT USING (can_read_case(case_id));
CREATE POLICY invoice_write  ON invoice FOR ALL USING (app_role() = 'admin') WITH CHECK (app_role() = 'admin');
CREATE POLICY payment_select ON payment FOR SELECT USING (can_read_case(_invoice_case(invoice_id)));
CREATE POLICY payment_write  ON payment FOR ALL USING (app_role() = 'admin') WITH CHECK (app_role() = 'admin');

-- client / client_phone: admin all; client = self; lawyer = clients of their cases
CREATE POLICY client_select ON client FOR SELECT USING (can_read_client(client_id));
CREATE POLICY client_write  ON client FOR ALL USING (app_role() = 'admin') WITH CHECK (app_role() = 'admin');
CREATE POLICY client_phone_select ON client_phone FOR SELECT USING (can_read_client(client_id));
CREATE POLICY client_phone_write  ON client_phone FOR ALL USING (app_role() = 'admin') WITH CHECK (app_role() = 'admin');

-- party: visible if it is a party to a case the caller can see (case_party is itself RLS-filtered)
CREATE POLICY party_select ON party FOR SELECT
    USING (app_role() = 'admin' OR EXISTS (SELECT 1 FROM case_party cp WHERE cp.party_id = party.party_id));
CREATE POLICY party_write ON party FOR ALL USING (app_role() = 'admin') WITH CHECK (app_role() = 'admin');

-- nlp_analysis: follows its document
CREATE POLICY nlp_select ON nlp_analysis FOR SELECT USING (can_read_case(_doc_case(doc_id)));
CREATE POLICY nlp_write  ON nlp_analysis FOR ALL USING (app_role() = 'admin') WITH CHECK (app_role() = 'admin');
