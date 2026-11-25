"""Request bodies. Every model forbids unknown fields; cross-field rules use model_validator.

These checks are layer 2. They catch malformed input early with a precise field name, but the
database (layer 3) re-checks everything, including rules the API cannot know (e.g. a hearing date
vs. the case's filing date, the outstanding balance of an invoice, "already has a Lead").
"""
from __future__ import annotations

from datetime import date

from pydantic import EmailStr, Field, field_validator, model_validator

from .common import Hours, Id, LongText, Money, Name, Phone, Pincode, ShortText, StrictModel
from .enums import (AssignmentRole, CaseStatus, CaseType, ClientType, HearingOutcome, HearingPurpose,
                    NoteType, PaymentMode, Priority)


# ---- clients -------------------------------------------------------------------------
class ClientCreate(StrictModel):
    client_type: ClientType
    fname: Name = Field(description="First name, or the company name for Corporate clients")
    lname: Name | None = Field(None, max_length=60)
    email: EmailStr
    street: ShortText
    city: Name
    pincode: Pincode
    phones: list[Phone] = Field(min_length=1, max_length=3)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()

    @model_validator(mode="after")
    def _name_by_type(self):
        if self.client_type == ClientType.corporate and self.lname:
            raise ValueError("Corporate clients have no last name (company name goes in fname)")
        if self.client_type == ClientType.individual and not self.lname:
            raise ValueError("Individual clients need a last name")
        if len(set(self.phones)) != len(self.phones):
            raise ValueError("Duplicate phone numbers")
        return self


class ClientUpdate(StrictModel):
    email: EmailStr | None = None
    street: ShortText | None = None
    city: Name | None = None
    pincode: Pincode | None = None
    phones: list[Phone] | None = Field(None, min_length=1, max_length=3)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str | None) -> str | None:
        return v.lower() if v else v

    @model_validator(mode="after")
    def _not_empty(self):
        if not self.model_fields_set:
            raise ValueError("Nothing to update")
        if self.phones and len(set(self.phones)) != len(self.phones):
            raise ValueError("Duplicate phone numbers")
        return self


# ---- cases ---------------------------------------------------------------------------
class CaseCreate(StrictModel):
    client_id: Id
    court_id: Id
    court_case_no: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z][A-Za-z&.()]{0,15} \d{1,6}/\d{4}$",
                               description="Registry number, e.g. 'O.S. 1452/2024' or 'Crl.P. 233/2025'")
    title: ShortText
    case_type: CaseType
    priority: Priority = Priority.medium
    filing_date: date | None = Field(None, description="Defaults to app_today() in the database")

    @field_validator("title")
    @classmethod
    def _title_vs(cls, v: str) -> str:
        if " vs " not in v:
            raise ValueError("Title must look like '<Petitioner> vs <Respondent>'")
        return v


class CaseUpdate(StrictModel):
    status: CaseStatus | None = None
    priority: Priority | None = None
    closing_date: date | None = None

    @model_validator(mode="after")
    def _closing(self):
        if not self.model_fields_set:
            raise ValueError("Nothing to update")
        if self.status == CaseStatus.closed and self.closing_date is None:
            raise ValueError("closing_date is required when status is Closed")
        if self.closing_date is not None and self.status != CaseStatus.closed:
            raise ValueError("closing_date may only be set together with status Closed")
        return self


class AssignmentCreate(StrictModel):
    lawyer_id: Id
    role: AssignmentRole = AssignmentRole.associate
    assigned_date: date | None = None


# ---- hearings ------------------------------------------------------------------------
class HearingCreate(StrictModel):
    hearing_date: date
    purpose: HearingPurpose
    judge_id: Id


class HearingOutcomeIn(StrictModel):
    outcome: HearingOutcome


# ---- notes ---------------------------------------------------------------------------
class NoteCreate(StrictModel):
    note_type: NoteType
    content: LongText


# ---- billing -------------------------------------------------------------------------
class TimeEntryCreate(StrictModel):
    hours: Hours
    description: ShortText
    work_date: date | None = None


class InvoiceCreate(StrictModel):
    period_start: date
    period_end: date

    @model_validator(mode="after")
    def _period(self):
        if self.period_end < self.period_start:
            raise ValueError("period_end must be on or after period_start")
        if (self.period_end - self.period_start).days > 366:
            raise ValueError("A billing period cannot exceed one year")
        return self


class PaymentCreate(StrictModel):
    amount: Money
    mode: PaymentMode
    pay_date: date | None = None
