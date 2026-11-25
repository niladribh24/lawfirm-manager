// Mirrors of the PostgreSQL ENUM types (db/01_schema.sql) and api/app/schemas/enums.py.
export const CLIENT_TYPES = ["Individual", "Corporate"] as const;
export const CASE_TYPES = ["Civil", "Criminal", "Property", "Family"] as const;
export const CASE_STATUSES = ["Open", "In Progress", "Adjourned", "Closed"] as const;
export const PRIORITIES = ["Low", "Medium", "High", "Urgent"] as const;
export const ASSIGNMENT_ROLES = ["Lead", "Associate"] as const;
export const NOTE_TYPES = ["Research", "Client Meeting", "Strategy", "Court Update"] as const;
export const HEARING_PURPOSES = ["First Hearing", "Evidence", "Arguments", "Interim Order", "Final Arguments", "Judgment"] as const;
export const HEARING_OUTCOMES = ["Adjourned", "Order Reserved", "Interim Relief Granted", "Disposed", "Dismissed",
  "Decreed", "Acquitted", "Convicted"] as const;
export const FINAL_OUTCOMES = ["Disposed", "Dismissed", "Decreed", "Acquitted", "Convicted"] as const;
export const DOC_TYPES = ["FIR", "Petition", "Contract", "Sale Deed", "Lease Agreement", "Legal Notice", "Order",
  "Judgment", "Affidavit"] as const;
export const INVOICE_STATUSES = ["Unpaid", "Partially Paid", "Paid", "Overdue"] as const;
export const PAYMENT_MODES = ["UPI", "NEFT", "Cheque", "Card", "Cash"] as const;
export const SPECIALIZATIONS = ["Civil", "Criminal", "Property", "Family", "Corporate"] as const;

export type Role = "admin" | "lawyer" | "client";
export type CaseType = (typeof CASE_TYPES)[number];
export type CaseStatus = (typeof CASE_STATUSES)[number];
export type Priority = (typeof PRIORITIES)[number];
export type DocType = (typeof DOC_TYPES)[number];

// Same rule as doc_type_allowed() in db/02_functions.sql
export function docTypeAllowed(doc: string, caseType: string): boolean {
  const only: Record<string, string> = {
    FIR: "Criminal", "Sale Deed": "Property", "Lease Agreement": "Property", Petition: "Family", Contract: "Civil",
  };
  return !only[doc] || only[doc] === caseType;
}
