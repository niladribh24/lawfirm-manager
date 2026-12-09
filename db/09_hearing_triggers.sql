-- =====================================================================================
-- 09_hearing_triggers.sql — case closing and the closed-case rule, enforced for direct SQL too.
--
-- Until now both rules lived only in the functions the API calls:
--   * record_hearing_outcome() closed the case on a final outcome, and
--   * schedule_hearing() refused a hearing on a closed case.
-- A direct UPDATE hearing SET outcome = 'Decreed' left the case Open, and a direct INSERT INTO hearing
-- on a closed case was accepted. These two triggers close that gap:
--
--   trg_block_closed_case  BEFORE INSERT ON hearing                 no new hearing on a Closed case
--   trg_close_case         AFTER INSERT OR UPDATE OF outcome ON hearing
--                          final outcome (Decreed, Disposed, Dismissed, Acquitted, Convicted)
--                          -> legal_case.status = 'Closed', closing_date = hearing_date
--
-- record_hearing_outcome() keeps all its checks, but now leaves the closing to trg_close_case, so a
-- case is closed exactly once (one UPDATE of legal_case, one audit_log row).
-- Seeding (app.bulk_load = on) loads closed cases before their past hearings, so both triggers stand
-- aside while it runs, like the audit trigger. Safe to run again (idempotent).
-- =====================================================================================
BEGIN;

CREATE OR REPLACE FUNCTION trg_block_closed_case() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    c legal_case;
BEGIN
    IF current_setting('app.bulk_load', true) = 'on' THEN
        RETURN NEW;
    END IF;
    SELECT * INTO c FROM legal_case WHERE case_id = NEW.case_id;
    IF FOUND AND c.status = 'Closed' THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001',
            MESSAGE = format('Case %s is closed (on %s)', c.court_case_no, c.closing_date),
            HINT = 'No hearings can be scheduled on a closed case.';
    END IF;
    RETURN NEW;
END $$;

-- SECURITY DEFINER: whoever may record the outcome may close the case it ends (the case row is
-- written by the table owner; the legal_case audit trigger still records the acting app user).
CREATE OR REPLACE FUNCTION trg_close_case() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF current_setting('app.bulk_load', true) = 'on' THEN
        RETURN NULL;
    END IF;
    UPDATE legal_case SET status = 'Closed', closing_date = NEW.hearing_date
    WHERE case_id = NEW.case_id AND status <> 'Closed';
    RETURN NULL;
END $$;

DROP TRIGGER IF EXISTS trg_block_closed_case ON hearing;
CREATE TRIGGER trg_block_closed_case BEFORE INSERT ON hearing
    FOR EACH ROW EXECUTE FUNCTION trg_block_closed_case();

DROP TRIGGER IF EXISTS trg_close_case ON hearing;
CREATE TRIGGER trg_close_case AFTER INSERT OR UPDATE OF outcome ON hearing
    FOR EACH ROW WHEN (NEW.outcome IS NOT NULL AND is_final_outcome(NEW.outcome))
    EXECUTE FUNCTION trg_close_case();

REVOKE ALL ON FUNCTION trg_block_closed_case(), trg_close_case() FROM PUBLIC;

-- Same checks and result as db/02; the closing itself is now done once, by trg_close_case.
CREATE OR REPLACE FUNCTION record_hearing_outcome(p_case_id int, p_hearing_no int, p_outcome hearing_outcome)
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
        v_status := 'Closed';                      -- closed by trg_close_case on the UPDATE above
    ELSE
        v_status := CASE WHEN p_outcome = 'Adjourned' THEN 'Adjourned' ELSE 'In Progress' END;
        UPDATE legal_case SET status = v_status WHERE case_id = p_case_id;
    END IF;
    RETURN v_status;
END $$;

COMMIT;
