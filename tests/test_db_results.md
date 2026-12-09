# Database test results (Table 6.3)

`pytest tests/test_db.py` on 2026-12-09 23:58, against the throwaway database `legal_cms_test` (schema db/01..09 + the synthetic seed; see tests/dbtools.py).

| ID | Result | Observed |
|---|---|---|
| T1 | Pass | CheckViolation [23514]: new row for relation "client" violates check constraint "chk_client_pincode" (constraint chk_client_pincode) |
| T2 | Pass | UniqueViolation [23505]: duplicate key value violates unique constraint "uq_client_email" (constraint uq_client_email) |
| T3 | Pass | UPDATE: RaiseException [P0001]: Supervisor 5 enrolled on 2007-08-09, not before lawyer 5 (2007-08-09) / INSERT: CheckViolation [23514]: new row for relation "lawyer" violates check constraint "chk_lawyer_not_own_supervisor" (constraint chk_lawyer_not_own_supervisor) |
| T4 | Fail | direct INSERT: UniqueViolation [23505]: duplicate key value violates unique constraint "uq_one_lead_per_case" (constraint uq_one_lead_per_case) / assign_lawyer_to_case(..., 'Lead'): RaiseException [P0001]: Case TEST/CIV/741026100 already has a Lead lawyer (lawyer_id 6); old Lead kept: {6: 'Lead'} / AssertionError: assign_lawyer_to_case() does not demote the old Lead; it rejects the second Lead |
| T5 | Fail | no exception; WARNING: Aarini Kattimani has no Civil specialization (has: Corporate); assignment saved as Associate / AssertionError: assign_lawyer_to_case() only raises a WARNING for a specialisation mismatch |
| T6 | Pass | CheckViolation [23514]: new row for relation "hearing" violates check constraint "chk_hearing_next_after_date" (constraint chk_hearing_next_after_date) |
| T7 | Pass | outcome 'Final Judgment': InvalidTextRepresentation [22P02]: invalid input value for enum hearing_outcome: "Final Judgment" / record_hearing_outcome(..., 'Decreed') -> Closed; case status Closed, closing_date 2026-03-01; closed by trigger trg_close_case, 1 closing UPDATE of legal_case in audit_log |
| T8 | Pass | schedule_hearing(): RaiseException [P0001]: Case TEST/CIV/854662300 is closed (on 2026-03-01) |
| T9 | Pass | record_payment(): RaiseException [P0001]: Overpayment rejected: Rs 16521.00 exceeds the outstanding balance of Rs 16520.00 on invoice 5 / direct INSERT: RaiseException [P0001]: Payment of Rs 16521.00 would exceed invoice 5 total Rs 16520.00 (already paid Rs 0.00) |
| T10 | Pass | invoice 21 total Rs 10325.00: Rs 5162.50 -> Partially Paid (outstanding 5162.50); Rs 5162.50 -> Paid (outstanding 0.00) |
| T11 | Pass | invoice 22 total Rs 92040.00, each session pays Rs 55224.00: session 2 waited for the row lock (0.41 s), then got: RaiseException [P0001]: Overpayment rejected: Rs 55224.00 exceeds the outstanding balance of Rs 36816.00 on invoice 22; stored 1 payment(s), sum Rs 55224.00 |
| T12 | Not implemented | Not implemented: document has no file_hash column or unique constraint on file content; the same file uploaded twice was stored twice (2 rows, doc_ids [159, 160]) |
| T13 | Pass | 2298-byte PDF -> 2998 chars; run_document: Done; analysis_status = 'Done' (values {Pending,Processing,Done,Failed}; there is no 'Completed') / stored: type Civil (0.842), parties ['Reva Kamath/PERSON', 'Varada Housing Finance Ltd./ORG'], citations ['(2016) 13 SCC 376', '(2019) 13 SCC 836'] |
| T14 | Not implemented | uploaded 2026-11-30, deadline 2026-12-05: nlp_analysis.urgency_flag = True; legal_case.priority = Medium (was Medium) / Not implemented: no trigger or procedure changes legal_case.priority from an urgent analysis (urgency_flag = true is set correctly) |
| T15 | Pass | lawyer 1: own case 1 visible (1 row); case 2 rows visible {'legal_case': 0, 'document': 0, 'hearing': 0, 'invoice': 0, 'v_case_document_insights': 0} (actually {'document': 2, 'hearing': 4}); upload to it: RaiseException [P0001]: You are not assigned to case 2 (C.C. 21404/2024) |
| T16 | Pass | as lawyer 1: query parsed as tsquery "'1' <-> '1'"; 0 documents and 0 cases returned; documents that legitimately match that tsquery: 0; visible to this lawyer: 12 of 158 |
| T17 | Pass | lawyer 1 renamed document 60: audit_log row {'operation': 'UPDATE', 'old': 'FIR No. 0172/2025 - Vijayanagar PS', 'new': 'T17 renamed title', 'changed_by': '3'} |
| T18 | Fail | SQL path: semantic_documents() over document_chunk (pgvector cosine, best chunk per document): rank of target document: doc 97 for 'fatal crash: a motorcyclist was killed by a reckless motorist' -> #1; doc 130 for 'spouse seeks to end the wedding because of emotional abuse' -> #9; doc 99 for 'counterfeit autograph on proxy paperwork, farmland sold by an impostor' -> #2 / assert False |
| T19 | Pass | direct UPDATE outcome 'Decreed' -> case Closed, closing_date 2026-03-01; direct INSERT of a hearing with outcome 'Dismissed' -> case Closed, closing_date 2026-04-10; control: direct UPDATE outcome 'Adjourned' -> case Open; closing UPDATEs in audit_log: 1 and 1 |
| T20 | Pass | direct INSERT INTO hearing on the closed case: RaiseException [P0001]: Case TEST/CIV/207436300 is closed (on 2026-03-01) / control, same INSERT on an open case: accepted |
