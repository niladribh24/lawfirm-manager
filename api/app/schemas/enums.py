"""Python mirrors of the PostgreSQL ENUM types in db/01_schema.sql (values must match exactly).
tests/test_validation.py::test_enums_match_database checks them against pg_enum."""
from enum import Enum


class ClientType(str, Enum):
    individual = "Individual"
    corporate = "Corporate"


class CourtType(str, Enum):
    supreme = "Supreme Court"
    high = "High Court"
    district = "District Court"
    family = "Family Court"
    city_civil = "City Civil Court"
    magistrate = "Magistrate Court"


class Specialization(str, Enum):
    civil = "Civil"
    criminal = "Criminal"
    property = "Property"
    family = "Family"
    corporate = "Corporate"


class CaseType(str, Enum):
    civil = "Civil"
    criminal = "Criminal"
    property = "Property"
    family = "Family"


class CaseStatus(str, Enum):
    open = "Open"
    in_progress = "In Progress"
    adjourned = "Adjourned"
    closed = "Closed"


class Priority(str, Enum):
    low = "Low"
    medium = "Medium"
    high = "High"
    urgent = "Urgent"


class AssignmentRole(str, Enum):
    lead = "Lead"
    associate = "Associate"


class PartyType(str, Enum):
    individual = "Individual"
    organization = "Organization"
    state = "State"


class PartyRole(str, Enum):
    petitioner = "Petitioner"
    respondent = "Respondent"
    accused = "Accused"
    complainant = "Complainant"
    witness = "Witness"


class NoteType(str, Enum):
    research = "Research"
    client_meeting = "Client Meeting"
    strategy = "Strategy"
    court_update = "Court Update"


class HearingPurpose(str, Enum):
    first_hearing = "First Hearing"
    evidence = "Evidence"
    arguments = "Arguments"
    interim_order = "Interim Order"
    final_arguments = "Final Arguments"
    judgment = "Judgment"


class HearingOutcome(str, Enum):
    adjourned = "Adjourned"
    order_reserved = "Order Reserved"
    interim_relief_granted = "Interim Relief Granted"
    disposed = "Disposed"
    dismissed = "Dismissed"
    decreed = "Decreed"
    acquitted = "Acquitted"
    convicted = "Convicted"


class DocType(str, Enum):
    fir = "FIR"
    petition = "Petition"
    contract = "Contract"
    sale_deed = "Sale Deed"
    lease_agreement = "Lease Agreement"
    legal_notice = "Legal Notice"
    order = "Order"
    judgment = "Judgment"
    affidavit = "Affidavit"


class FileFormat(str, Enum):
    pdf = "pdf"
    docx = "docx"
    txt = "txt"


class AnalysisStatus(str, Enum):
    pending = "Pending"
    processing = "Processing"
    done = "Done"
    failed = "Failed"


class InvoiceStatus(str, Enum):
    unpaid = "Unpaid"
    partially_paid = "Partially Paid"
    paid = "Paid"
    overdue = "Overdue"


class PaymentMode(str, Enum):
    upi = "UPI"
    neft = "NEFT"
    cheque = "Cheque"
    card = "Card"
    cash = "Cash"


class UserRole(str, Enum):
    admin = "admin"
    lawyer = "lawyer"
    client = "client"


# python enum class -> postgres type name (used by the consistency test)
DB_ENUMS = {
    "client_type": ClientType, "court_type": CourtType, "specialization": Specialization,
    "case_type": CaseType, "case_status": CaseStatus, "priority": Priority,
    "assignment_role": AssignmentRole, "party_type": PartyType, "party_role": PartyRole,
    "note_type": NoteType, "hearing_purpose": HearingPurpose, "hearing_outcome": HearingOutcome,
    "doc_type": DocType, "file_format": FileFormat, "analysis_status": AnalysisStatus,
    "invoice_status": InvoiceStatus, "payment_mode": PaymentMode, "user_role": UserRole,
}
