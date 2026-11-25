-- =====================================================================================
-- 06_indexes.sql — secondary indexes
-- Every foreign-key column is indexed (a FK whose columns are the leading columns of the
-- primary key is already covered by the PK index; noted below).
-- =====================================================================================
SET client_min_messages = warning;

-- D5
CREATE INDEX idx_judge_court_id              ON judge (court_id);
-- D1   client_phone(client_id)                -> covered by PK (client_id, phone)
-- D3
CREATE INDEX idx_lawyer_supervisor_id        ON lawyer (supervisor_id);
--      lawyer_specialization(lawyer_id)        -> covered by PK (lawyer_id, specialization)
-- D2
CREATE INDEX idx_legal_case_client_id        ON legal_case (client_id);
CREATE INDEX idx_legal_case_court_id         ON legal_case (court_id);
--      case_assignment(case_id)                -> covered by PK (case_id, lawyer_id)
CREATE INDEX idx_case_assignment_lawyer_id   ON case_assignment (lawyer_id);
--      case_party(case_id)                     -> covered by PK (case_id, party_id)
CREATE INDEX idx_case_party_party_id         ON case_party (party_id);
CREATE INDEX idx_case_note_case_id           ON case_note (case_id);
CREATE INDEX idx_case_note_lawyer_id         ON case_note (lawyer_id);
-- D4   hearing(case_id)                        -> covered by PK (case_id, hearing_no)
CREATE INDEX idx_hearing_judge_id            ON hearing (judge_id);
-- D6
CREATE INDEX idx_document_case_hearing       ON document (case_id, hearing_no);   -- FK case_id and FK (case_id, hearing_no)
-- D8   nlp_analysis(doc_id)                    -> covered by PK (doc_id, analysis_no)
-- D9
CREATE INDEX idx_time_entry_case_id_date     ON time_entry (case_id, work_date);   -- billing-period sums
CREATE INDEX idx_time_entry_lawyer_id        ON time_entry (lawyer_id);
CREATE INDEX idx_invoice_case_id             ON invoice (case_id);
CREATE INDEX idx_invoice_client_id           ON invoice (client_id);
--      payment(invoice_id)                     -> covered by PK (invoice_id, payment_no)
--      app_user(lawyer_id), app_user(client_id) -> covered by UNIQUE constraints

-- Full-text search over document title (weight A) + text (weight B)
CREATE INDEX idx_document_search_vector      ON document USING GIN (search_vector);

-- Query-pattern indexes
CREATE INDEX idx_hearing_date                ON hearing (hearing_date);
CREATE INDEX idx_legal_case_status_type      ON legal_case (status, case_type);
CREATE INDEX idx_invoice_status_due          ON invoice (status, due_date);
CREATE INDEX idx_document_analysis_pending   ON document (upload_date) WHERE analysis_status = 'Pending';
CREATE INDEX idx_audit_log_table_time        ON audit_log (table_name, changed_at);
