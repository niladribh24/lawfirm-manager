import { api } from "./client";
import type {
  AppUserRow, AuditRow, CaseDetail, CaseRow, Client, Court, Dashboard, DocFull, DocMeta, Hearing, InvoiceFull, InvoiceRow, Lawyer, Me,
  LawyerCaseRow, LawyerDirectoryRow, Note, Page, SearchResult, TimeEntry,
} from "../lib/types";
import { caseInsightsSchema, deadlinePageSchema, documentInsightSchema, reanalyzeSchema } from "../lib/insights";

type Params = Record<string, string | number | undefined | null>;
const clean = (p: Params) => Object.fromEntries(Object.entries(p).filter(([, v]) => v !== "" && v != null));
const get = <T,>(url: string, params: Params = {}) => api.get<T>(url, { params: clean(params) }).then((r) => r.data);
const post = <T,>(url: string, body: unknown) => api.post<T>(url, body).then((r) => r.data);
const patch = <T,>(url: string, body: unknown) => api.patch<T>(url, body).then((r) => r.data);

export const login = (username: string, password: string) =>
  api.post<{ access_token: string; role: string }>("/auth/login", new URLSearchParams({ username, password }), {
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
  }).then((r) => r.data);
export const me = () => get<Me>("/auth/me");

export const dashboard = () => get<Dashboard>("/reports/dashboard");
export const courts = () => get<Court[]>("/courts");

export const listCases = (p: Params) => get<Page<CaseRow>>("/cases", p);
export const getCase = (id: number) => get<CaseDetail>(`/cases/${id}`);
export const createCase = (body: unknown) => post<CaseRow>("/cases", body);
export const updateCase = (id: number, body: unknown) => patch<CaseRow>(`/cases/${id}`, body);
export const assignLawyer = (id: number, body: unknown) =>
  post<{ message: string; warning: boolean }>(`/cases/${id}/assignments`, body);

export const listHearings = (caseId: number) => get<Hearing[]>(`/cases/${caseId}/hearings`);
export const scheduleHearing = (caseId: number, body: unknown) => post<Hearing>(`/cases/${caseId}/hearings`, body);
export const recordOutcome = (caseId: number, no: number, body: unknown) =>
  post<{ case_status: string }>(`/cases/${caseId}/hearings/${no}/outcome`, body);

export const listDocuments = (caseId: number) => get<Page<DocMeta>>(`/cases/${caseId}/documents`, { size: 100 });
export const getDocument = (id: number) => get<DocFull>(`/documents/${id}`);
export const uploadDocument = (caseId: number, form: FormData) =>
  api.post<DocMeta & { extracted_chars: number }>(`/cases/${caseId}/documents`, form).then((r) => r.data);

export const listNotes = (caseId: number) => get<Note[]>(`/cases/${caseId}/notes`);
export const addNote = (caseId: number, body: unknown) => post<Note>(`/cases/${caseId}/notes`, body);

export const listTime = (caseId: number) => get<Page<TimeEntry>>(`/cases/${caseId}/time-entries`, { size: 100 });
export const logTime = (caseId: number, body: unknown) => post<TimeEntry>(`/cases/${caseId}/time-entries`, body);
export const generateInvoice = (caseId: number, body: unknown) => post<InvoiceRow>(`/cases/${caseId}/invoices`, body);
export const listInvoices = (p: Params) => get<Page<InvoiceRow>>("/invoices", p);
export const getInvoice = (id: number) => get<InvoiceFull>(`/invoices/${id}`);
export const recordPayment = (id: number, body: unknown) =>
  post<{ payment_no: number; status: string; outstanding: number }>(`/invoices/${id}/payments`, body);

export const listClients = (p: Params) => get<Page<Client>>("/clients", p);
export const createClient = (body: unknown) => post<Client>("/clients", body);
export const updateClient = (id: number, body: unknown) => patch<Client>(`/clients/${id}`, body);

export const listLawyers = (p: Params) => get<Page<Lawyer>>("/lawyers", p);
export const lawyerDirectory = (p: Params) => get<Page<LawyerDirectoryRow>>("/lawyers/directory", p);
export const lawyerCases = (id: string, p: Params) =>
  get<{ lawyer: LawyerDirectoryRow; cases: Page<LawyerCaseRow> }>(`/lawyers/${encodeURIComponent(id)}/cases`, p);
export const search = (q: string, limit = 20, mode: "keyword" | "semantic" = "keyword") =>
  get<SearchResult>("/search", { q, limit, mode });

export interface ChatTurn { role: "user" | "assistant"; content: string }
export interface ChatSource { kind: "case" | "document"; id: number; case_id: number; label: string }
export interface ChatReply { answer: string; sources: ChatSource[]; model: string; context_found: boolean }
export const chat = (body: { question: string; case_id?: number | null; history?: ChatTurn[] }) =>
  post<ChatReply>("/chat", body);
export const auditLog = (p: Params) => get<Page<AuditRow>>("/audit", p);

// ---- accounts
export const register = (body: unknown) =>
  post<{ access_token: string; role: string; user_id: number; client_id: number }>("/auth/register", body);
export const listUsers = (p: Params) => get<Page<AppUserRow>>("/users", p);
export const createLawyerUser = (body: unknown) => post<AppUserRow>("/users/lawyers", body);
export const createAdminUser = (body: unknown) => post<AppUserRow>("/users/admins", body);
export const resetPassword = (id: number, body: unknown) => post<{ message: string }>(`/users/${id}/password`, body);
export const setUserActive = (id: number, is_active: boolean) => patch<AppUserRow>(`/users/${id}/active`, { is_active });

// ---- document insights (NLP); responses are parsed with the Zod mirrors of the Pydantic models
export const caseInsights = (caseId: number) =>
  get<unknown>(`/cases/${caseId}/insights`).then((d) => caseInsightsSchema.parse(d));
export const documentAnalysis = (docId: number) =>
  get<unknown>(`/documents/${docId}/analysis`).then((d) => documentInsightSchema.parse(d));
export const reanalyze = (docId: number) =>
  api.post<unknown>(`/documents/${docId}/reanalyze`).then((r) => reanalyzeSchema.parse(r.data));
export const deadlines = (p: Params) => get<unknown>("/reports/deadlines", p).then((d) => deadlinePageSchema.parse(d));
