-- =====================================================================================
-- 05_views.sql — reporting views (DFD 6.0 Search & case insights, 8.0 Reports)
-- security_invoker = true: every view runs with the caller's privileges and RLS, so a
-- lawyer's or client's report only ever aggregates rows they are allowed to see.
-- Derived attributes (experience_yrs, duration_days, outstanding, ...) live here only.
-- =====================================================================================
SET client_min_messages = warning;

CREATE VIEW v_lawyer WITH (security_invoker = true) AS
SELECT l.lawyer_id,
       l.bar_id,
       l.fname,
       l.lname,
       l.fname || ' ' || l.lname                                   AS full_name,
       l.email,
       l.phone,
       l.enrollment_date,
       date_part('year', age(app_today(), l.enrollment_date))::int AS experience_yrs,
       l.hourly_rate,
       l.supervisor_id,
       s.fname || ' ' || s.lname                                   AS supervisor_name,
       (SELECT string_agg(ls.specialization::text, ', ' ORDER BY ls.specialization)
          FROM lawyer_specialization ls WHERE ls.lawyer_id = l.lawyer_id) AS specializations
FROM lawyer l
LEFT JOIN lawyer s ON s.lawyer_id = l.supervisor_id;

CREATE VIEW v_case WITH (security_invoker = true) AS
SELECT c.case_id,
       c.court_case_no,
       c.title,
       c.case_type,
       c.status,
       c.priority,
       c.filing_date,
       c.closing_date,
       coalesce(c.closing_date, app_today()) - c.filing_date AS duration_days,
       c.client_id,
       concat_ws(' ', cl.fname, cl.lname)                    AS client_name,
       c.court_id,
       ct.court_name,
       ct.court_type,
       a.lawyer_id                                           AS lead_lawyer_id,
       concat_ws(' ', l.fname, l.lname)                      AS lead_lawyer_name
FROM legal_case c
LEFT JOIN client cl          ON cl.client_id = c.client_id
JOIN court ct                ON ct.court_id = c.court_id
LEFT JOIN case_assignment a  ON a.case_id = c.case_id AND a.role = 'Lead'
LEFT JOIN lawyer l           ON l.lawyer_id = a.lawyer_id;

CREATE VIEW v_upcoming_hearings WITH (security_invoker = true) AS
SELECT h.case_id,
       c.court_case_no,
       c.title,
       c.priority,
       h.hearing_no,
       h.hearing_date,
       h.hearing_date - app_today()      AS days_left,
       h.purpose,
       j.name                            AS judge_name,
       ct.court_name,
       concat_ws(' ', l.fname, l.lname)  AS lead_lawyer_name
FROM hearing h
JOIN legal_case c           ON c.case_id = h.case_id
JOIN judge j                ON j.judge_id = h.judge_id
JOIN court ct               ON ct.court_id = c.court_id
LEFT JOIN case_assignment a ON a.case_id = c.case_id AND a.role = 'Lead'
LEFT JOIN lawyer l          ON l.lawyer_id = a.lawyer_id
WHERE h.hearing_date BETWEEN app_today() AND app_today() + 7;

CREATE VIEW v_overdue_invoices WITH (security_invoker = true) AS
SELECT i.invoice_id,
       i.case_id,
       c.court_case_no,
       i.client_id,
       concat_ws(' ', cl.fname, cl.lname)                AS client_name,
       i.issue_date,
       i.due_date,
       app_today() - i.due_date                          AS days_overdue,
       i.total_amount,
       coalesce(p.paid, 0)                               AS amount_paid,
       i.total_amount - coalesce(p.paid, 0)              AS outstanding,
       i.status
FROM invoice i
JOIN legal_case c   ON c.case_id = i.case_id
LEFT JOIN client cl ON cl.client_id = i.client_id
LEFT JOIN (SELECT invoice_id, sum(amount) AS paid FROM payment GROUP BY invoice_id) p ON p.invoice_id = i.invoice_id
WHERE i.due_date < app_today()
  AND i.total_amount > coalesce(p.paid, 0);

CREATE VIEW v_caseload_per_lawyer WITH (security_invoker = true) AS
SELECT l.lawyer_id,
       l.fname || ' ' || l.lname                                                    AS lawyer_name,
       count(a.case_id)                                                             AS total_cases,
       count(*) FILTER (WHERE c.status <> 'Closed')                                 AS active_cases,
       count(*) FILTER (WHERE a.role = 'Lead' AND c.status <> 'Closed')             AS active_as_lead,
       count(*) FILTER (WHERE c.status <> 'Closed' AND c.priority IN ('High', 'Urgent')) AS active_high_priority,
       (SELECT coalesce(sum(t.hours), 0) FROM time_entry t WHERE t.lawyer_id = l.lawyer_id) AS hours_logged
FROM lawyer l
LEFT JOIN case_assignment a ON a.lawyer_id = l.lawyer_id
LEFT JOIN legal_case c      ON c.case_id = a.case_id
GROUP BY l.lawyer_id, l.fname, l.lname;

-- Win record per lawyer (Lead or Associate), derived from the final hearing outcome and the side our client was on.
--   Decreed / Dismissed  : won by the side that brought the case / the side that resisted it
--   Convicted / Acquitted: won by the prosecution side / the accused
--   Disposed             : no winner, so not a decided case; nor is a case whose client is not among its parties
-- The Accused normally resists, except in a criminal petition ("X vs State"), recognised by its Respondent.
CREATE VIEW v_lawyer_win_record WITH (security_invoker = true) AS
WITH side AS (
    SELECT c.case_id, h.outcome, cp.party_role,
           CASE cp.party_role
               WHEN 'Petitioner'  THEN true
               WHEN 'Respondent'  THEN false
               WHEN 'Accused'     THEN f.accused_filed
               WHEN 'Complainant' THEN NOT f.accused_filed
           END AS brought_case
    FROM legal_case c
    JOIN client cl ON cl.client_id = c.client_id
    JOIN hearing h ON h.case_id = c.case_id AND h.outcome IN ('Decreed', 'Dismissed', 'Convicted', 'Acquitted')
    CROSS JOIN LATERAL (SELECT x.party_role FROM case_party x JOIN party p ON p.party_id = x.party_id
                        WHERE x.case_id = c.case_id AND p.name = concat_ws(' ', cl.fname, cl.lname)
                          AND x.party_role <> 'Witness'
                        ORDER BY x.party_id LIMIT 1) cp
    CROSS JOIN LATERAL (SELECT EXISTS (SELECT 1 FROM case_party r WHERE r.case_id = c.case_id
                                       AND r.party_role = 'Respondent') AS accused_filed) f
    WHERE c.status = 'Closed'
), result AS (
    SELECT case_id,
           CASE outcome
               WHEN 'Decreed'   THEN brought_case
               WHEN 'Dismissed' THEN NOT brought_case
               WHEN 'Convicted' THEN party_role <> 'Accused'
               WHEN 'Acquitted' THEN party_role = 'Accused'
           END AS won
    FROM side
)
SELECT l.lawyer_id,
       count(r.won)                                                        AS decided_cases,
       count(*) FILTER (WHERE r.won)                                       AS won_cases,
       round(100.0 * count(*) FILTER (WHERE r.won) / nullif(count(r.won), 0))::int AS win_rate_pct   -- NULL = no decided case
FROM lawyer l
LEFT JOIN case_assignment a ON a.lawyer_id = l.lawyer_id
LEFT JOIN result r          ON r.case_id = a.case_id
GROUP BY l.lawyer_id;

CREATE VIEW v_revenue_by_case_type WITH (security_invoker = true) AS
SELECT c.case_type,
       count(*)                                         AS invoices,
       sum(i.subtotal)                                  AS fees_billed,
       sum(i.gst_amount)                                AS gst_billed,
       sum(i.total_amount)                              AS total_billed,
       coalesce(sum(p.paid), 0)                         AS collected,
       sum(i.total_amount) - coalesce(sum(p.paid), 0)   AS outstanding
FROM invoice i
JOIN legal_case c ON c.case_id = i.case_id
LEFT JOIN (SELECT invoice_id, sum(amount) AS paid FROM payment GROUP BY invoice_id) p ON p.invoice_id = i.invoice_id
GROUP BY c.case_type;

CREATE VIEW v_case_summary WITH (security_invoker = true) AS
SELECT c.case_id,
       c.court_case_no,
       c.title,
       c.case_type,
       c.status,
       c.priority,
       (SELECT count(*) FROM hearing h WHERE h.case_id = c.case_id)                               AS hearings,
       (SELECT max(h.hearing_date) FROM hearing h WHERE h.case_id = c.case_id
                                                    AND h.hearing_date <= app_today())            AS last_hearing_date,
       (SELECT min(h.hearing_date) FROM hearing h WHERE h.case_id = c.case_id
                                                    AND h.hearing_date > app_today())             AS next_hearing_date,
       (SELECT count(*) FROM document d WHERE d.case_id = c.case_id)                              AS documents,
       (SELECT count(*) FROM invoice i WHERE i.case_id = c.case_id AND i.status <> 'Paid')        AS open_invoices,
       (SELECT coalesce(sum(i.total_amount), 0) FROM invoice i WHERE i.case_id = c.case_id)
         - (SELECT coalesce(sum(p.amount), 0) FROM payment p JOIN invoice i USING (invoice_id)
            WHERE i.case_id = c.case_id)                                                          AS outstanding_amount
FROM legal_case c;

-- View privileges (underlying table privileges + RLS still apply because of security_invoker)
GRANT SELECT ON v_lawyer, v_case, v_upcoming_hearings, v_overdue_invoices, v_caseload_per_lawyer,
                v_revenue_by_case_type, v_case_summary TO role_admin, role_lawyer;
GRANT SELECT ON v_lawyer_win_record TO role_admin;      -- used only when an admin assigns a lawyer
GRANT SELECT ON v_lawyer, v_case, v_upcoming_hearings, v_overdue_invoices, v_case_summary TO role_client;
