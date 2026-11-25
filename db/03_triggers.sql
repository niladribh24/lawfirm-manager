-- =====================================================================================
-- 03_triggers.sql — audit trail, updated_at, and cross-row / cross-table rules that a
-- CHECK constraint cannot express. Validation trigger functions are SECURITY DEFINER so
-- they see every row they need regardless of the caller's RLS visibility.
-- All rule violations raise ERRCODE 'P0001' with MESSAGE + HINT.
-- =====================================================================================
SET client_min_messages = warning;

-- -------------------------------------------------------------------------------------
-- Generic audit trigger. TG_ARGV = primary-key column names.
-- changed_by = current_setting('app.user_id') set by set_app_context(); falls back to the
-- database user. Large / secret columns are redacted. Suspended while app.bulk_load = on.
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_audit() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    v_old jsonb;
    v_new jsonb;
    v_row jsonb;
    v_pk  jsonb := '{}'::jsonb;
    k     text;
BEGIN
    IF current_setting('app.bulk_load', true) = 'on' THEN
        RETURN NULL;
    END IF;
    IF TG_OP IN ('UPDATE', 'DELETE') THEN v_old := to_jsonb(OLD) - 'search_vector'; END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN v_new := to_jsonb(NEW) - 'search_vector'; END IF;
    IF TG_OP = 'UPDATE' AND (v_old - 'updated_at') = (v_new - 'updated_at') THEN
        RETURN NULL;                                     -- no real change
    END IF;
    IF TG_TABLE_NAME = 'app_user' THEN
        v_old := CASE WHEN v_old IS NULL THEN NULL ELSE jsonb_set(v_old, '{password_hash}', '"[redacted]"') END;
        v_new := CASE WHEN v_new IS NULL THEN NULL ELSE jsonb_set(v_new, '{password_hash}', '"[redacted]"') END;
    ELSIF TG_TABLE_NAME = 'document' THEN
        v_old := CASE WHEN v_old IS NULL THEN NULL
                      ELSE jsonb_set(v_old, '{content_text}', to_jsonb(format('[%s chars]', length(v_old ->> 'content_text')))) END;
        v_new := CASE WHEN v_new IS NULL THEN NULL
                      ELSE jsonb_set(v_new, '{content_text}', to_jsonb(format('[%s chars]', length(v_new ->> 'content_text')))) END;
    END IF;
    v_row := coalesce(v_new, v_old);
    FOREACH k IN ARRAY TG_ARGV LOOP
        v_pk := v_pk || jsonb_build_object(k, v_row -> k);
    END LOOP;
    INSERT INTO audit_log (table_name, operation, row_pk, old_data, new_data, changed_by)
    VALUES (TG_TABLE_NAME, TG_OP, v_pk, v_old, v_new,
            coalesce(nullif(current_setting('app.user_id', true), ''), 'db:' || session_user));
    RETURN NULL;
END $$;

CREATE TRIGGER trg_legal_case_audit      AFTER INSERT OR UPDATE OR DELETE ON legal_case      FOR EACH ROW EXECUTE FUNCTION trg_audit('case_id');
CREATE TRIGGER trg_case_assignment_audit AFTER INSERT OR UPDATE OR DELETE ON case_assignment FOR EACH ROW EXECUTE FUNCTION trg_audit('case_id', 'lawyer_id');
CREATE TRIGGER trg_hearing_audit         AFTER INSERT OR UPDATE OR DELETE ON hearing         FOR EACH ROW EXECUTE FUNCTION trg_audit('case_id', 'hearing_no');
CREATE TRIGGER trg_document_audit        AFTER INSERT OR UPDATE OR DELETE ON document        FOR EACH ROW EXECUTE FUNCTION trg_audit('doc_id');
CREATE TRIGGER trg_invoice_audit         AFTER INSERT OR UPDATE OR DELETE ON invoice         FOR EACH ROW EXECUTE FUNCTION trg_audit('invoice_id');
CREATE TRIGGER trg_payment_audit         AFTER INSERT OR UPDATE OR DELETE ON payment         FOR EACH ROW EXECUTE FUNCTION trg_audit('invoice_id', 'payment_no');
CREATE TRIGGER trg_app_user_audit        AFTER INSERT OR UPDATE OR DELETE ON app_user        FOR EACH ROW EXECUTE FUNCTION trg_audit('user_id');
-- accounts: self-registered clients and admin-created lawyers are audited too
CREATE TRIGGER trg_client_audit          AFTER INSERT OR UPDATE OR DELETE ON client          FOR EACH ROW EXECUTE FUNCTION trg_audit('client_id');
CREATE TRIGGER trg_lawyer_audit          AFTER INSERT OR UPDATE OR DELETE ON lawyer          FOR EACH ROW EXECUTE FUNCTION trg_audit('lawyer_id');

-- -------------------------------------------------------------------------------------
-- updated_at maintenance
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

DO $$
DECLARE t text;
BEGIN
    FOR t IN SELECT c.table_name FROM information_schema.columns c
             WHERE c.table_schema = 'public' AND c.column_name = 'updated_at'
             ORDER BY c.table_name LOOP
        EXECUTE format('CREATE TRIGGER trg_%1$s_updated_at BEFORE UPDATE ON %1$I FOR EACH ROW EXECUTE FUNCTION trg_set_updated_at()', t);
    END LOOP;
END $$;

-- -------------------------------------------------------------------------------------
-- audit_log is append-only
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_audit_log_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION USING ERRCODE = 'P0001',
        MESSAGE = format('audit_log is append-only: %s is not allowed', TG_OP),
        HINT = 'Audit records can never be changed or removed.';
END $$;

CREATE TRIGGER trg_audit_log_no_update_delete BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION trg_audit_log_immutable();
CREATE TRIGGER trg_audit_log_no_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION trg_audit_log_immutable();

-- -------------------------------------------------------------------------------------
-- legal_case: court must fit the case type; cases with invoices cannot be deleted
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_legal_case_validate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE v_ct court_type; v_name text;
BEGIN
    SELECT court_type, court_name INTO v_ct, v_name FROM court WHERE court_id = NEW.court_id;
    IF FOUND AND NOT v_ct = ANY (allowed_court_types(NEW.case_type)) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('A %s case cannot be in a %s (%s)', NEW.case_type, v_ct, v_name),
            HINT = format('%s cases go to: %s', NEW.case_type, array_to_string(allowed_court_types(NEW.case_type), ', '));
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_legal_case_validate BEFORE INSERT OR UPDATE OF court_id, case_type ON legal_case
    FOR EACH ROW EXECUTE FUNCTION trg_legal_case_validate();

CREATE FUNCTION trg_legal_case_block_delete() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE n int;
BEGIN
    SELECT count(*) INTO n FROM invoice WHERE case_id = OLD.case_id;
    IF n > 0 THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Case %s (%s) has %s invoice(s) and cannot be deleted', OLD.case_id, OLD.court_case_no, n),
            HINT = 'Financial records must be retained; close the case instead of deleting it.';
    END IF;
    RETURN OLD;
END $$;

CREATE TRIGGER trg_legal_case_block_delete BEFORE DELETE ON legal_case
    FOR EACH ROW EXECUTE FUNCTION trg_legal_case_block_delete();

-- -------------------------------------------------------------------------------------
-- Dates of child rows must not precede the case filing date
-- (case_assignment.assigned_date, case_party.engagement_date, document.upload_date)
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_not_before_filing() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    v_col    text := TG_ARGV[0];
    v_date   date := (to_jsonb(NEW) ->> TG_ARGV[0])::date;
    v_filing date;
    v_no     text;
BEGIN
    SELECT filing_date, court_case_no INTO v_filing, v_no FROM legal_case WHERE case_id = NEW.case_id;
    IF FOUND AND v_date < v_filing THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('%s.%s %s is before the filing date %s of case %s', TG_TABLE_NAME, v_col, v_date, v_filing, v_no),
            HINT = format('%s must be on or after legal_case.filing_date.', v_col);
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_case_assignment_dates BEFORE INSERT OR UPDATE ON case_assignment
    FOR EACH ROW EXECUTE FUNCTION trg_not_before_filing('assigned_date');
CREATE TRIGGER trg_case_party_dates BEFORE INSERT OR UPDATE ON case_party
    FOR EACH ROW EXECUTE FUNCTION trg_not_before_filing('engagement_date');

-- -------------------------------------------------------------------------------------
-- document: doc type must fit the case type; upload not before filing
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_document_validate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE c legal_case;
BEGIN
    SELECT * INTO c FROM legal_case WHERE case_id = NEW.case_id;
    IF NOT FOUND THEN RETURN NEW; END IF;                 -- FK reports it
    IF NOT doc_type_allowed(NEW.doc_type, c.case_type) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('A %s cannot be attached to %s case %s', NEW.doc_type, c.case_type, c.court_case_no),
            HINT = 'FIR -> Criminal; Sale Deed / Lease Agreement -> Property; Petition -> Family; Contract -> Civil.';
    END IF;
    IF NEW.upload_date < c.filing_date THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('upload_date %s is before the filing date %s of case %s', NEW.upload_date, c.filing_date, c.court_case_no),
            HINT = 'Documents are uploaded to a case after it is filed.';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_document_validate BEFORE INSERT OR UPDATE OF case_id, doc_type, upload_date ON document
    FOR EACH ROW EXECUTE FUNCTION trg_document_validate();

-- -------------------------------------------------------------------------------------
-- hearing: after filing, judge sits at the case's court, no outcome in the future,
-- strictly increasing dates in hearing_no order
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_hearing_validate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    c      legal_case;
    v_jc   int;
    v_jn   text;
    v_prev hearing;
    v_next hearing;
BEGIN
    SELECT * INTO c FROM legal_case WHERE case_id = NEW.case_id;
    IF NOT FOUND THEN RETURN NEW; END IF;
    IF NEW.hearing_date <= c.filing_date THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Hearing date %s is not after the filing date %s of case %s', NEW.hearing_date, c.filing_date, c.court_case_no),
            HINT = 'hearing_date > legal_case.filing_date.';
    END IF;
    SELECT court_id, name INTO v_jc, v_jn FROM judge WHERE judge_id = NEW.judge_id;
    IF FOUND AND v_jc <> c.court_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Judge %s (court %s) does not sit at court %s where case %s is listed', v_jn, v_jc, c.court_id, c.court_case_no),
            HINT = 'Choose a judge whose judge.court_id equals legal_case.court_id.';
    END IF;
    IF NEW.outcome IS NOT NULL AND NEW.hearing_date > app_today() THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Outcome "%s" recorded for hearing on %s, which is in the future (today %s)', NEW.outcome, NEW.hearing_date, app_today()),
            HINT = 'Future hearings must have outcome NULL.';
    END IF;
    IF TG_OP = 'INSERT' AND EXISTS (SELECT 1 FROM hearing WHERE case_id = NEW.case_id AND hearing_no = NEW.hearing_no) THEN
        RETURN NEW;                                       -- let the primary key report the duplicate
    END IF;
    SELECT * INTO v_prev FROM hearing WHERE case_id = NEW.case_id AND hearing_no < NEW.hearing_no ORDER BY hearing_no DESC LIMIT 1;
    IF FOUND AND NEW.hearing_date <= v_prev.hearing_date THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Hearing #%s on %s is not after hearing #%s on %s', NEW.hearing_no, NEW.hearing_date, v_prev.hearing_no, v_prev.hearing_date),
            HINT = 'Hearings of a case are strictly increasing in date.';
    END IF;
    SELECT * INTO v_next FROM hearing WHERE case_id = NEW.case_id AND hearing_no > NEW.hearing_no ORDER BY hearing_no LIMIT 1;
    IF FOUND AND NEW.hearing_date >= v_next.hearing_date THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Hearing #%s on %s is not before hearing #%s on %s', NEW.hearing_no, NEW.hearing_date, v_next.hearing_no, v_next.hearing_date),
            HINT = 'Hearings of a case are strictly increasing in date.';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_hearing_validate BEFORE INSERT OR UPDATE OF case_id, hearing_no, hearing_date, judge_id, outcome ON hearing
    FOR EACH ROW EXECUTE FUNCTION trg_hearing_validate();

-- -------------------------------------------------------------------------------------
-- case_note / time_entry: the lawyer must be assigned to the case, and not before assignment
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_lawyer_assigned() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    v_col      text := TG_ARGV[0];
    v_date     date := (to_jsonb(NEW) ->> TG_ARGV[0])::date;
    v_assigned date;
    c          legal_case;
BEGIN
    SELECT * INTO c FROM legal_case WHERE case_id = NEW.case_id;
    IF NOT FOUND THEN RETURN NEW; END IF;
    SELECT assigned_date INTO v_assigned FROM case_assignment WHERE case_id = NEW.case_id AND lawyer_id = NEW.lawyer_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Lawyer %s is not assigned to case %s', NEW.lawyer_id, c.court_case_no),
            HINT = format('Only lawyers listed in case_assignment for case %s may write %s rows.', NEW.case_id, TG_TABLE_NAME);
    END IF;
    IF v_date < v_assigned THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('%s.%s %s is before lawyer %s was assigned to case %s (%s)', TG_TABLE_NAME, v_col, v_date, NEW.lawyer_id, c.court_case_no, v_assigned),
            HINT = format('%s must be on or after case_assignment.assigned_date.', v_col);
    END IF;
    IF TG_TABLE_NAME = 'time_entry' AND c.closing_date IS NOT NULL AND v_date > c.closing_date THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Work dated %s is after case %s closed on %s', v_date, c.court_case_no, c.closing_date),
            HINT = 'Billable hours can only be logged up to the closing date.';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_case_note_author BEFORE INSERT OR UPDATE OF case_id, lawyer_id, created_on ON case_note
    FOR EACH ROW EXECUTE FUNCTION trg_lawyer_assigned('created_on');
CREATE TRIGGER trg_time_entry_lawyer BEFORE INSERT OR UPDATE OF case_id, lawyer_id, work_date ON time_entry
    FOR EACH ROW EXECUTE FUNCTION trg_lawyer_assigned('work_date');

-- -------------------------------------------------------------------------------------
-- lawyer: supervisor must have enrolled earlier
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_lawyer_supervisor() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE v_enr date;
BEGIN
    IF NEW.supervisor_id IS NULL THEN RETURN NEW; END IF;
    SELECT enrollment_date INTO v_enr FROM lawyer WHERE lawyer_id = NEW.supervisor_id;
    IF FOUND AND v_enr >= NEW.enrollment_date THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Supervisor %s enrolled on %s, not before lawyer %s (%s)', NEW.supervisor_id, v_enr, NEW.lawyer_id, NEW.enrollment_date),
            HINT = 'A lawyer is supervised by someone more senior (earlier enrollment_date).';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_lawyer_supervisor BEFORE INSERT OR UPDATE OF supervisor_id, enrollment_date ON lawyer
    FOR EACH ROW EXECUTE FUNCTION trg_lawyer_supervisor();

-- -------------------------------------------------------------------------------------
-- judge: appointment date cannot be in the future
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_judge_validate() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.appointed_on > app_today() THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Judge appointment date %s is in the future (today %s)', NEW.appointed_on, app_today()),
            HINT = 'Record a judge once appointed.';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_judge_validate BEFORE INSERT OR UPDATE OF appointed_on ON judge
    FOR EACH ROW EXECUTE FUNCTION trg_judge_validate();

-- -------------------------------------------------------------------------------------
-- invoice: billed client must be the case's client
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_invoice_validate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE v_client int;
BEGIN
    SELECT client_id INTO v_client FROM legal_case WHERE case_id = NEW.case_id;
    IF FOUND AND v_client IS DISTINCT FROM NEW.client_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Invoice client %s is not the client (%s) of case %s', NEW.client_id, v_client, NEW.case_id),
            HINT = 'invoice.client_id must equal legal_case.client_id; use generate_invoice().';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_invoice_validate BEFORE INSERT OR UPDATE OF case_id, client_id ON invoice
    FOR EACH ROW EXECUTE FUNCTION trg_invoice_validate();

-- -------------------------------------------------------------------------------------
-- payment: not before issue, never more than the invoice total; refresh status after
-- -------------------------------------------------------------------------------------
CREATE FUNCTION trg_payment_validate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    i      invoice;
    v_paid numeric(12,2);
BEGIN
    SELECT * INTO i FROM invoice WHERE invoice_id = NEW.invoice_id FOR UPDATE;
    IF NOT FOUND THEN RETURN NEW; END IF;
    IF NEW.pay_date < i.issue_date THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Payment date %s is before invoice %s was issued (%s)', NEW.pay_date, i.invoice_id, i.issue_date),
            HINT = 'pay_date >= invoice.issue_date.';
    END IF;
    SELECT coalesce(sum(amount), 0) INTO v_paid FROM payment
    WHERE invoice_id = NEW.invoice_id
      AND (TG_OP = 'INSERT' OR payment_no <> OLD.payment_no);
    IF v_paid + NEW.amount > i.total_amount THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Payment of Rs %s would exceed invoice %s total Rs %s (already paid Rs %s)',
                             NEW.amount, i.invoice_id, i.total_amount, v_paid),
            HINT = 'SUM(payments) <= invoice.total_amount; record at most the outstanding balance.';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER trg_payment_validate BEFORE INSERT OR UPDATE ON payment
    FOR EACH ROW EXECUTE FUNCTION trg_payment_validate();

CREATE FUNCTION trg_payment_refresh_invoice() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    PERFORM refresh_invoice_status(coalesce(NEW.invoice_id, OLD.invoice_id));
    RETURN NULL;
END $$;

CREATE TRIGGER trg_payment_refresh_invoice AFTER INSERT OR UPDATE OR DELETE ON payment
    FOR EACH ROW EXECUTE FUNCTION trg_payment_refresh_invoice();
