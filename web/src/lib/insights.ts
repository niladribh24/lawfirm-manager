/**
 * Response schemas for the document-insight endpoints. Mirrors api/app/schemas/insights.py
 * (Pydantic), which mirrors the JSON shapes CHECKed in db/07_nlp_search.sql. Responses are parsed
 * with these (see api/endpoints.ts), so a drift between API and UI fails loudly instead of
 * rendering undefined.
 */
import { z } from "zod";

const isoDate = z.string().regex(/^\d{4}-\d{2}-\d{2}$/);

export const ANALYSIS_STATUSES = ["Pending", "Processing", "Done", "Failed"] as const;
export const analysisStatus = z.enum(ANALYSIS_STATUSES);
export type AnalysisStatus = z.infer<typeof analysisStatus>;

export const deadlineStatus = z.enum(["past", "urgent", "upcoming", "later"]);
export type DeadlineStatus = z.infer<typeof deadlineStatus>;

export const partySchema = z.object({
  name: z.string(),
  kind: z.enum(["PERSON", "ORG"]),
  role: z.enum(["Petitioner", "Respondent", "Accused", "Complainant", "Witness"]).nullable(),
  role_label: z.string().nullable(),
});
export type Party = z.infer<typeof partySchema>;

export const dateMentionSchema = z.object({ date: isoDate, text: z.string(), sentence: z.string() });
export const sectionSchema = z.object({ text: z.string(), kind: z.enum(["section", "order", "article"]) });
export const citationSchema = z.object({ text: z.string(), reporter: z.string(), case_name: z.string().nullable() });
export const clauseSchema = z.object({ number: z.string(), heading: z.string(), type: z.string().nullable() });

export const deadlineSchema = z.object({
  date: isoDate,
  trigger: z.string(),
  sentence: z.string(),
  days_left: z.number().int(),
  status: deadlineStatus,
  urgent_at_upload: z.boolean(),
  primary: z.boolean(),
});
export type Deadline = z.infer<typeof deadlineSchema>;

export const typeScoresSchema = z.object({
  scores: z.record(z.number()),
  evidence: z.record(z.array(z.string())),
});

export const documentInsightSchema = z.object({
  doc_id: z.number().int(),
  case_id: z.number().int(),
  title: z.string(),
  doc_type: z.string(),
  upload_date: isoDate,
  analysis_status: analysisStatus,
  analysis_error: z.string().nullable(),
  analysis_no: z.number().int().nullable(),
  model_version: z.string().nullable(),
  analyzed_on: z.string().nullable(),
  summary: z.string().nullable(),
  predicted_type: z.string().nullable(),
  confidence: z.number().min(0).max(1).nullable(),
  urgency_flag: z.boolean().nullable(),
  type_mismatch: z.boolean(),
  parties: z.array(partySchema),
  dates: z.array(dateMentionSchema),
  sections: z.array(sectionSchema),
  citations: z.array(citationSchema),
  clauses: z.array(clauseSchema),
  deadlines: z.array(deadlineSchema),
  type_scores: typeScoresSchema,
});
export type DocumentInsight = z.infer<typeof documentInsightSchema>;

export const caseDeadlineSchema = deadlineSchema.extend({ doc_id: z.number().int(), doc_title: z.string() });

export const caseInsightsSchema = z.object({
  case_id: z.number().int(),
  case_type: z.string(),
  documents_total: z.number().int(),
  by_status: z.record(z.number().int()),
  predicted_types: z.record(z.number().int()),
  parties: z.array(partySchema),
  deadlines: z.array(caseDeadlineSchema),
  documents: z.array(documentInsightSchema),
});
export type CaseInsights = z.infer<typeof caseInsightsSchema>;

export const reanalyzeSchema = z.object({ doc_id: z.number().int(), analysis_status: analysisStatus, message: z.string() });

export const deadlineRowSchema = z.object({
  deadline_date: isoDate,
  days_left: z.number().int(),
  status: deadlineStatus,
  trigger: z.string(),
  sentence: z.string(),
  is_primary: z.boolean(),
  doc_id: z.number().int(),
  doc_title: z.string(),
  doc_type: z.string(),
  case_id: z.number().int(),
  court_case_no: z.string(),
  case_title: z.string(),
  case_type: z.string(),
  priority: z.string(),
  client_id: z.number().int(),
  client_name: z.string(),
  lead_lawyer_id: z.number().int().nullable(),
  lead_lawyer_name: z.string().nullable(),
});
export type DeadlineRow = z.infer<typeof deadlineRowSchema>;

export const deadlinePageSchema = z.object({
  items: z.array(deadlineRowSchema), page: z.number().int(), size: z.number().int(), total: z.number().int(),
});

/** A document still being worked on: poll until it settles. */
export const inFlight = (s: string) => s === "Pending" || s === "Processing";
