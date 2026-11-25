"""Shared validation types (layer 2). Same patterns as the CHECK constraints in db/01_schema.sql."""
from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

PINCODE_RE = r"^[1-9][0-9]{5}$"
PHONE_RE = r"^\+91[6-9][0-9]{9}$"
BAR_ID_RE = r"^[A-Z]{2,3}/[0-9]{3,5}/[0-9]{4}$"

Pincode = Annotated[str, StringConstraints(pattern=PINCODE_RE)]
Phone = Annotated[str, StringConstraints(pattern=PHONE_RE)]
BarId = Annotated[str, StringConstraints(pattern=BAR_ID_RE)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=120)]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=250)]
LongText = Annotated[str, StringConstraints(min_length=1, max_length=4000)]
Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
Hours = Annotated[Decimal, Field(ge=Decimal("0.5"), le=Decimal("24"), multiple_of=Decimal("0.5"),
                                 max_digits=4, decimal_places=1)]
Id = Annotated[int, Field(gt=0, lt=2_147_483_647)]


class StrictModel(BaseModel):
    """Base for every request body: unknown fields are rejected, strings trimmed."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    size: int
    total: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    field: str | None = None
    source: str
    hint: str | None = None
    details: list[dict[str, Any]] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


ERROR_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Missing / invalid / expired token"},
    403: {"model": ErrorResponse, "description": "Role not allowed (API) or no DB privilege"},
    404: {"model": ErrorResponse, "description": "Not found - or hidden by Row-Level Security"},
    409: {"model": ErrorResponse, "description": "Unique / foreign-key conflict (database)"},
    422: {"model": ErrorResponse, "description": "Rejected by Pydantic (source=api) or by a DB rule (source=database)"},
}
