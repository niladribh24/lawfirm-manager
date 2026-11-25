/**
 * Validation layer 1 (browser). Mirrors the Pydantic models in api/app/schemas/requests.py, which
 * mirror the CHECK constraints in db/01_schema.sql. Forms validate the RAW string values (zodResolver
 * with raw: true) and build the request payload themselves, so the "Validation demo" toggle can send
 * exactly what was typed to the API.
 */
import { z } from "zod";
import {
  ASSIGNMENT_ROLES, CASE_STATUSES, CASE_TYPES, CLIENT_TYPES, DOC_TYPES, HEARING_OUTCOMES, HEARING_PURPOSES,
  NOTE_TYPES, PAYMENT_MODES, PRIORITIES, docTypeAllowed,
} from "./enums";

export const PINCODE_RE = /^[1-9][0-9]{5}$/;
export const PHONE_RE = /^\+91[6-9][0-9]{9}$/;
export const CASE_NO_RE = /^[A-Za-z][A-Za-z&.()]{0,15} \d{1,6}\/\d{4}$/;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

const req = (max: number, label = "This field") =>
  z.string().trim().min(1, `${label} is required`).max(max, `${label} must be at most ${max} characters`);
const optDate = z.string().refine((v) => v === "" || ISO_DATE.test(v), "Use a valid date").optional();
const reqDate = z.string().regex(ISO_DATE, "Pick a date");
const enumOf = <T extends readonly [string, ...string[]]>(vals: T, label: string) =>
  z.string().refine((v) => (vals as readonly string[]).includes(v), `Choose a valid ${label}`);
const positiveId = (label: string) => z.string().regex(/^[1-9]\d*$/, `Choose a ${label}`);

/** money: positive, at most 2 decimals (Pydantic: Decimal gt=0, decimal_places=2) */
export const moneyString = z.string().trim()
  .regex(/^\d+(\.\d{1,2})?$/, "Enter an amount like 1500 or 1500.50 (max 2 decimals)")
  .refine((v) => Number(v) > 0, "Amount must be greater than 0");

export const phonesString = z.string().trim().superRefine((v, ctx) => {
  const list = v.split(",").map((s) => s.trim()).filter(Boolean);
  if (list.length < 1 || list.length > 3) ctx.addIssue({ code: "custom", message: "Enter 1 to 3 phone numbers, comma-separated" });
  const bad = list.find((p) => !PHONE_RE.test(p));
  if (bad) ctx.addIssue({ code: "custom", message: `${bad} is not a +91 mobile number (e.g. +919812345678)` });
  if (new Set(list).size !== list.length) ctx.addIssue({ code: "custom", message: "Duplicate phone numbers" });
});
export const splitPhones = (v: string) => v.split(",").map((s) => s.trim()).filter(Boolean);

// ---- clients ------------------------------------------------------------------------
export const clientSchema = z.object({
  client_type: enumOf(CLIENT_TYPES, "client type"),
  fname: req(120, "Name"),
  lname: z.string().trim().max(60, "Last name must be at most 60 characters"),
  email: z.string().trim().email("Enter a valid email address"),
  street: req(250, "Street"),
  city: req(120, "City"),
  pincode: z.string().trim().regex(PINCODE_RE, "Pincode must be 6 digits and not start with 0"),
  phones: phonesString,
}).superRefine((v, ctx) => {
  if (v.client_type === "Corporate" && v.lname) ctx.addIssue({ code: "custom", path: ["lname"], message: "Corporate clients have no last name" });
  if (v.client_type === "Individual" && !v.lname) ctx.addIssue({ code: "custom", path: ["lname"], message: "Individual clients need a last name" });
});
export type ClientForm = z.input<typeof clientSchema>;

export const clientUpdateSchema = z.object({
  email: z.string().trim().email("Enter a valid email address"),
  street: req(250, "Street"),
  city: req(120, "City"),
  pincode: z.string().trim().regex(PINCODE_RE, "Pincode must be 6 digits and not start with 0"),
  phones: phonesString,
});
export type ClientUpdateForm = z.input<typeof clientUpdateSchema>;

// ---- cases --------------------------------------------------------------------------
export const caseSchema = z.object({
  client_id: positiveId("client"),
  court_id: positiveId("court"),
  court_case_no: z.string().trim().regex(CASE_NO_RE, "Format: 'O.S. 1452/2024' or 'Crl.P. 233/2025'"),
  title: req(250, "Title").refine((v) => v.includes(" vs "), "Title must look like '<Petitioner> vs <Respondent>'"),
  case_type: enumOf(CASE_TYPES, "case type"),
  priority: enumOf(PRIORITIES, "priority"),
  filing_date: optDate,
});
export type CaseForm = z.input<typeof caseSchema>;

export const caseUpdateSchema = (filingDate?: string) => z.object({
  status: enumOf(CASE_STATUSES, "status"),
  priority: enumOf(PRIORITIES, "priority"),
  closing_date: optDate,
}).superRefine((v, ctx) => {
  if (v.status === "Closed" && !v.closing_date) ctx.addIssue({ code: "custom", path: ["closing_date"], message: "closing_date is required when status is Closed" });
  if (v.status !== "Closed" && v.closing_date) ctx.addIssue({ code: "custom", path: ["closing_date"], message: "Only set a closing date when closing the case" });
  if (filingDate && v.closing_date && v.closing_date < filingDate)
    ctx.addIssue({ code: "custom", path: ["closing_date"], message: `Closing date cannot be before the filing date (${filingDate})` });
});
export type CaseUpdateForm = z.input<ReturnType<typeof caseUpdateSchema>>;

export const assignmentSchema = z.object({
  lawyer_id: positiveId("lawyer"),
  role: enumOf(ASSIGNMENT_ROLES, "role"),
});
export type AssignmentForm = z.input<typeof assignmentSchema>;

// ---- hearings (context: the case's filing date and last hearing) ---------------------
export const hearingSchema = (filingDate: string, lastHearing?: string) => z.object({
  hearing_date: reqDate,
  purpose: enumOf(HEARING_PURPOSES, "purpose"),
  judge_id: positiveId("judge"),
}).superRefine((v, ctx) => {
  if (v.hearing_date && v.hearing_date <= filingDate)
    ctx.addIssue({ code: "custom", path: ["hearing_date"], message: `Hearing must be after the filing date (${filingDate})` });
  else if (lastHearing && v.hearing_date <= lastHearing)
    ctx.addIssue({ code: "custom", path: ["hearing_date"], message: `Hearing must be after the previous hearing (${lastHearing})` });
});
export type HearingForm = z.input<ReturnType<typeof hearingSchema>>;

export const outcomeSchema = (caseType: string) => z.object({
  outcome: enumOf(HEARING_OUTCOMES, "outcome"),
}).superRefine((v, ctx) => {
  if (["Acquitted", "Convicted"].includes(v.outcome) && caseType !== "Criminal")
    ctx.addIssue({ code: "custom", path: ["outcome"], message: `"${v.outcome}" is only valid for Criminal cases` });
  if (v.outcome === "Decreed" && caseType === "Criminal")
    ctx.addIssue({ code: "custom", path: ["outcome"], message: "A criminal case cannot be Decreed" });
});
export type OutcomeForm = z.input<ReturnType<typeof outcomeSchema>>;

// ---- documents ----------------------------------------------------------------------
export const MAX_UPLOAD = 10 * 1024 * 1024;
export const uploadSchema = (caseType: string) => z.object({
  doc_type: enumOf(DOC_TYPES, "document type"),
  title: z.string().trim().max(250, "Title must be at most 250 characters"),
  file: z.custom<File | null>((f) => f instanceof File, "Choose a file"),
}).superRefine((v, ctx) => {
  if (v.doc_type && !docTypeAllowed(v.doc_type, caseType))
    ctx.addIssue({ code: "custom", path: ["doc_type"], message: `A ${v.doc_type} cannot be attached to a ${caseType} case` });
  if (v.file instanceof File) {
    const ext = v.file.name.split(".").pop()?.toLowerCase() ?? "";
    if (!["pdf", "docx", "txt"].includes(ext)) ctx.addIssue({ code: "custom", path: ["file"], message: "Only .pdf, .docx and .txt files" });
    if (v.file.size > MAX_UPLOAD) ctx.addIssue({ code: "custom", path: ["file"], message: "File exceeds 10 MB" });
    if (v.file.size === 0) ctx.addIssue({ code: "custom", path: ["file"], message: "File is empty" });
  }
});
export type UploadForm = z.input<ReturnType<typeof uploadSchema>>;

// ---- notes & billing ----------------------------------------------------------------
export const noteSchema = z.object({
  note_type: enumOf(NOTE_TYPES, "note type"),
  content: req(4000, "Note"),
});
export type NoteForm = z.input<typeof noteSchema>;

export const timeEntrySchema = z.object({
  hours: z.string().trim()
    .regex(/^\d+(\.\d)?$/, "Hours must be a number like 1.5")
    .refine((v) => Number(v) >= 0.5 && Number(v) <= 24, "Hours must be between 0.5 and 24")
    .refine((v) => (Number(v) * 2) % 1 === 0, "Hours must be in steps of 0.5"),
  description: req(250, "Description"),
  work_date: optDate,
});
export type TimeEntryForm = z.input<typeof timeEntrySchema>;

export const invoiceSchema = z.object({
  period_start: reqDate,
  period_end: reqDate,
}).superRefine((v, ctx) => {
  if (v.period_start && v.period_end && v.period_end < v.period_start)
    ctx.addIssue({ code: "custom", path: ["period_end"], message: "period_end must be on or after period_start" });
});
export type InvoiceForm = z.input<typeof invoiceSchema>;

export const paymentSchema = (outstanding: number) => z.object({
  amount: moneyString,
  mode: enumOf(PAYMENT_MODES, "payment mode"),
  pay_date: optDate,
}).superRefine((v, ctx) => {
  const amt = Number(v.amount);
  if (amt > outstanding + 1e-9)
    ctx.addIssue({ code: "custom", path: ["amount"], message: `Amount exceeds the outstanding balance (${outstanding.toFixed(2)})` });
  if (v.mode === "Cash" && amt >= 200000)
    ctx.addIssue({ code: "custom", path: ["amount"], message: "Cash receipts of Rs 2,00,000 or more are not allowed" });
});
export type PaymentForm = z.input<ReturnType<typeof paymentSchema>>;

// ---- accounts (mirrors api/app/schemas/accounts.py) ---------------------------------
export const USERNAME_RE = /^[a-z0-9][a-z0-9._-]{2,59}$/;
export const BAR_ID_RE = /^[A-Z]{2,3}\/[0-9]{3,5}\/[0-9]{4}$/;

export function passwordChecks(pw: string) {
  return [
    { label: "10+ characters", ok: pw.length >= 10 },
    { label: "upper-case letter", ok: /[A-Z]/.test(pw) },
    { label: "lower-case letter", ok: /[a-z]/.test(pw) },
    { label: "digit", ok: /\d/.test(pw) },
    { label: "symbol", ok: /[^A-Za-z0-9]/.test(pw) },
  ];
}
const password = z.string().max(128, "At most 128 characters").superRefine((v, ctx) => {
  const missing = passwordChecks(v).filter((c) => !c.ok).map((c) => c.label);
  if (missing.length) ctx.addIssue({ code: "custom", message: `Password needs: ${missing.join(", ")}` });
});
const passwordPair = { password, password_confirm: z.string() };
const matchPasswords = (v: { password: string; password_confirm: string }, ctx: z.RefinementCtx) => {
  if (v.password !== v.password_confirm) ctx.addIssue({ code: "custom", path: ["password_confirm"], message: "Passwords do not match" });
};
const username = z.string().trim().toLowerCase().regex(USERNAME_RE, "3–60 characters: lower-case letters, digits, . _ -");

export const signupSchema = z.object({
  client_type: enumOf(CLIENT_TYPES, "client type"),
  fname: req(120, "Name"),
  lname: z.string().trim().max(60, "Last name must be at most 60 characters"),
  email: z.string().trim().email("Enter a valid email address"),
  phone: z.string().trim().regex(PHONE_RE, "Use a +91 mobile number, e.g. +919812345678"),
  street: req(250, "Street"),
  city: req(120, "City"),
  pincode: z.string().trim().regex(PINCODE_RE, "Pincode must be 6 digits and not start with 0"),
  username,
  ...passwordPair,
}).superRefine((v, ctx) => {
  if (v.client_type === "Corporate" && v.lname) ctx.addIssue({ code: "custom", path: ["lname"], message: "Companies have no last name" });
  if (v.client_type === "Individual" && !v.lname) ctx.addIssue({ code: "custom", path: ["lname"], message: "Enter your last name" });
  matchPasswords(v, ctx);
});
export type SignupForm = z.input<typeof signupSchema>;

export const lawyerCreateSchema = z.object({
  username,
  bar_id: z.string().trim().regex(BAR_ID_RE, "Format: KAR/1234/2015"),
  fname: req(60, "First name"),
  lname: req(60, "Last name"),
  email: z.string().trim().email("Enter a valid email address"),
  phone: z.string().trim().regex(PHONE_RE, "Use a +91 mobile number"),
  enrollment_date: reqDate,
  hourly_rate: moneyString,
  supervisor_id: z.string(),
  specializations: z.array(z.string()).min(1, "Choose at least one").max(3, "At most three"),
  ...passwordPair,
}).superRefine((v, ctx) => {
  if (BAR_ID_RE.test(v.bar_id) && v.enrollment_date && v.bar_id.slice(-4) !== v.enrollment_date.slice(0, 4))
    ctx.addIssue({ code: "custom", path: ["bar_id"], message: "The year in the bar id must match the enrollment year" });
  matchPasswords(v, ctx);
});
export type LawyerCreateForm = z.input<typeof lawyerCreateSchema>;

export const adminCreateSchema = z.object({ username, ...passwordPair }).superRefine(matchPasswords);
export type AdminCreateForm = z.input<typeof adminCreateSchema>;

export const passwordResetSchema = z.object(passwordPair).superRefine(matchPasswords);
export type PasswordResetForm = z.input<typeof passwordResetSchema>;
