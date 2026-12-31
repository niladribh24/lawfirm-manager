import type { Role } from "./enums";

export interface Page<T> { items: T[]; page: number; size: number; total: number }

export interface Me {
  user_id: number; username: string; role: Role; lawyer_id: number | null; client_id: number | null;
  profile: Record<string, unknown> | null;
}

export interface CaseRow {
  case_id: number; court_case_no: string; title: string; case_type: string; status: string; priority: string;
  filing_date: string; closing_date: string | null; duration_days: number; client_id: number; client_name: string;
  court_id: number; court_name: string; court_type: string; lead_lawyer_id: number | null; lead_lawyer_name: string | null;
}

export interface Hearing {
  case_id?: number; hearing_no: number; hearing_date: string; purpose: string; outcome: string | null;
  next_date: string | null; judge_id: number; judge_name: string;
}

export interface DocMeta {
  doc_id: number; case_id?: number; title: string; doc_type: string; file_format: string; upload_date: string;
  hearing_no: number | null; analysis_status: string; file_name: string | null; file_size_bytes: number | null;
}
export interface DocFull extends DocMeta { content_text: string }

export interface Note { note_id: number; note_type: string; content: string; created_on: string; lawyer_id: number; lawyer_name: string }

export interface InvoiceRow {
  invoice_id: number; case_id: number; court_case_no?: string; client_id?: number; period_start: string; period_end: string;
  issue_date: string; due_date: string; subtotal?: number; gst_amount?: number; total_amount: number; status: string;
  amount_paid: number; outstanding?: number;
}
export interface Payment { payment_no: number; amount: number; pay_date: string; mode: string }
export interface InvoiceFull extends InvoiceRow { payments: Payment[] }

export interface CaseDetail extends CaseRow {
  client: { client_id: number; name: string; client_type: string; email: string; city: string; phones: string[] } | null;
  court: { court_id: number; court_name: string; court_type: string; city: string; state: string };
  lawyers: { lawyer_id: number; name: string; role: string; assigned_date: string }[];
  parties: { party_id: number; name: string; party_type: string; party_role: string; engagement_date: string }[];
  hearings: Hearing[];
  documents: DocMeta[];
  notes: Note[] | null;
  invoices: InvoiceRow[];
}

export interface Client {
  client_id: number; fname: string; lname: string | null; name: string; client_type: string; email: string;
  street: string; city: string; pincode: string; reg_date: string; phones: string[];
}

export interface Lawyer {
  lawyer_id: number; bar_id: string; full_name: string; email: string; phone: string; enrollment_date: string;
  experience_yrs: number; hourly_rate: number; supervisor_id: number | null; supervisor_name: string | null;
  specializations: string | null;
}

export interface LawyerDirectoryRow extends Pick<Lawyer, "lawyer_id" | "full_name" | "bar_id" | "specializations"> {
  is_active: boolean | null;
  total_cases: number;
  current_cases: number;
  successes: number;
}

export interface LawyerCaseRow extends Pick<CaseRow, "case_id" | "court_case_no" | "title" | "status" | "case_type"> {
  assignment_role: string;
  final_outcome: string | null;
}

export interface Court {
  court_id: number; court_name: string; court_type: string; city: string; state: string;
  judges: { judge_id: number; name: string; designation: string }[];
}

export interface TimeEntry {
  entry_id: number; work_date: string; hours: number; description: string; lawyer_id: number; lawyer_name: string;
  hourly_rate: number; amount: number;
}

export interface UpcomingHearing {
  case_id: number; court_case_no: string; title: string; priority: string; hearing_no: number; hearing_date: string;
  days_left: number; purpose: string; judge_name: string; court_name: string; lead_lawyer_name: string;
}
export interface OverdueInvoice {
  invoice_id: number; case_id: number; court_case_no: string; client_id: number; client_name: string; issue_date: string;
  due_date: string; days_overdue: number; total_amount: number; amount_paid: number; outstanding: number; status: string;
}
export interface Dashboard {
  role: Role; today: string;
  cases_by_status: Record<string, number>; cases_by_type: Record<string, number>;
  documents_pending_analysis: number;
  totals: { open_cases: number; hearings_next_7_days: number; overdue_invoices: number; overdue_amount: number;
            billed: number; collected: number; active_lawyers?: number };
  upcoming_hearings: UpcomingHearing[]; overdue_invoices: OverdueInvoice[];
  caseload_per_lawyer?: { lawyer_id: number; lawyer_name: string; total_cases: number; active_cases: number;
                          active_as_lead: number; hours_logged: number }[];
  revenue_by_case_type?: { case_type: string; invoices: number; total_billed: number; collected: number; outstanding: number }[];
}

export interface SearchResult {
  query: string;
  documents: { doc_id: number; case_id: number; court_case_no: string; title: string; doc_type: string; file_format: string;
               upload_date: string; rank: number; snippet: string }[];
  cases: { case_id: number; court_case_no: string; title: string; case_type: string; status: string }[];
}

export interface AuditRow {
  audit_id: number; table_name: string; operation: string; row_pk: Record<string, unknown>; changed_by: string | null;
  changed_by_username: string | null; changed_by_role: string | null; changed_at: string;
  old_data: Record<string, unknown> | null; new_data: Record<string, unknown> | null;
}

export interface AppUserRow {
  user_id: number; username: string; role: "admin" | "lawyer" | "client"; is_active: boolean;
  lawyer_id: number | null; client_id: number | null; display_name: string; email: string | null;
  created_at: string; updated_at: string;
}
