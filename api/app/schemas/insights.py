"""Response models for the document-insight endpoints (mirrored by web/src/lib/insights.ts as Zod schemas).

The JSON shapes come from nlp/extract.py and are CHECKed in db/07_nlp_search.sql; fields the UI does
not use (e.g. a citation's year) are simply not declared here and are dropped from the response.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from .enums import AnalysisStatus

DeadlineStatus = Literal["past", "urgent", "upcoming", "later"]
PartyRole = Literal["Petitioner", "Respondent", "Accused", "Complainant", "Witness"]


class Party(BaseModel):
    name: str
    kind: Literal["PERSON", "ORG"]
    role: PartyRole | None = None              # case_party.party_role vocabulary
    role_label: str | None = None              # the document's own word: Plaintiff, Lessor, ...


class DateMention(BaseModel):
    date: date
    text: str
    sentence: str


class Section(BaseModel):
    text: str
    kind: Literal["section", "order", "article"]


class Citation(BaseModel):
    text: str
    reporter: str
    case_name: str | None = None


class Clause(BaseModel):
    number: str
    heading: str
    type: str | None = None


class Deadline(BaseModel):
    date: date
    trigger: str
    sentence: str
    days_left: int                             # from app_today(), recomputed at query time
    status: DeadlineStatus
    urgent_at_upload: bool
    primary: bool = False


class TypeScores(BaseModel):
    scores: dict[str, float] = {}
    evidence: dict[str, list[str]] = {}


class DocumentInsight(BaseModel):
    doc_id: int
    case_id: int
    title: str
    doc_type: str
    upload_date: date
    analysis_status: AnalysisStatus
    analysis_error: str | None = None
    analysis_no: int | None = None             # None until the first analysis is saved
    model_version: str | None = None
    analyzed_on: datetime | None = None
    summary: str | None = None
    predicted_type: str | None = None
    confidence: float | None = None
    urgency_flag: bool | None = None
    type_mismatch: bool = False                # predicted type differs from the case's type
    parties: list[Party] = []
    dates: list[DateMention] = []
    sections: list[Section] = []
    citations: list[Citation] = []
    clauses: list[Clause] = []
    deadlines: list[Deadline] = []
    type_scores: TypeScores = TypeScores()


class CaseDeadline(Deadline):
    doc_id: int
    doc_title: str


class CaseInsights(BaseModel):
    case_id: int
    case_type: str
    documents_total: int
    by_status: dict[str, int]                  # analysis_status -> count
    predicted_types: dict[str, int]            # predicted case type -> number of documents
    parties: list[Party]                       # distinct names across the case's documents
    deadlines: list[CaseDeadline]              # every deadline, earliest first (past ones included)
    documents: list[DocumentInsight]


class ReanalyzeOut(BaseModel):
    doc_id: int
    analysis_status: AnalysisStatus
    message: str


class DeadlineRow(BaseModel):
    deadline_date: date
    days_left: int
    status: DeadlineStatus
    trigger: str
    sentence: str
    is_primary: bool
    doc_id: int
    doc_title: str
    doc_type: str
    case_id: int
    court_case_no: str
    case_title: str
    case_type: str
    priority: str
    client_id: int
    client_name: str
    lead_lawyer_id: int | None = None
    lead_lawyer_name: str | None = None


class DeadlinePage(BaseModel):
    items: list[DeadlineRow]
    page: int
    size: int
    total: int
