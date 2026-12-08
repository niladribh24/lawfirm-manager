"""Uniform JSON errors.

    {"error": {"code": ..., "message": ..., "field": ..., "source": "api" | "database", "hint": ...}}

`source` tells the demo which validation layer stopped the request:
  "api"      - FastAPI / Pydantic (layer 2) or an API-level check
  "database" - a PostgreSQL constraint, trigger or SQL function (layer 3)
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import psycopg
from psycopg import errors as pgerr
from starlette.exceptions import HTTPException

log = logging.getLogger("legal_cms.errors")

_HTTP_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict",
               413: "payload_too_large", 415: "unsupported_media_type", 422: "validation_error",
               429: "too_many_requests"}


def error_body(code: str, message: str, *, field: str | None = None, source: str = "api",
               hint: str | None = None, details: list | None = None) -> dict:
    err = {"code": code, "message": message, "field": field, "source": source}
    if hint:
        err["hint"] = hint
    if details:
        err["details"] = details
    return {"error": err}


class ApiError(Exception):
    """An API-layer (layer 2) rejection that is not a Pydantic model error, e.g. upload checks."""

    def __init__(self, status_code: int, code: str, message: str, field: str | None = None):
        self.status_code, self.code, self.message, self.field = status_code, code, message, field


# SQLSTATE class -> (HTTP status, code)
_PG_MAP: list[tuple[type[Exception], int, str]] = [
    (pgerr.UniqueViolation, 409, "unique_violation"),
    (pgerr.ForeignKeyViolation, 409, "foreign_key_violation"),
    (pgerr.CheckViolation, 422, "check_violation"),
    (pgerr.NotNullViolation, 422, "not_null_violation"),
    (pgerr.RaiseException, 422, "business_rule_violation"),       # P0001 from our functions / triggers
    (pgerr.InsufficientPrivilege, 403, "insufficient_privilege"),
    (pgerr.InvalidTextRepresentation, 422, "invalid_value"),       # e.g. bad ENUM literal
    (pgerr.InvalidDatetimeFormat, 422, "invalid_value"),
    (pgerr.NumericValueOutOfRange, 422, "invalid_value"),
    (pgerr.StringDataRightTruncation, 422, "value_too_long"),
]


# Clean messages for the UNIQUE constraints users can actually hit (still reported as source=database)
_UNIQUE_MESSAGES = {
    "uq_client_email": ("email", "An account with this email address already exists"),
    "uq_app_user_username": ("username", "This username is already taken"),
    "uq_lawyer_email": ("email", "A lawyer with this email address already exists"),
    "uq_lawyer_bar_id": ("bar_id", "A lawyer with this bar id already exists"),
    "uq_case_court_case_no": ("court_case_no", "A case with this court case number already exists"),
    "client_phone_pkey": ("phone", "This phone number is already registered for the client"),
}


def _db_error(exc: psycopg.Error) -> JSONResponse:
    diag = exc.diag
    for cls, status, code in _PG_MAP:
        if isinstance(exc, cls):
            field = diag.column_name or diag.constraint_name
            message = diag.message_primary or str(exc)
            if isinstance(exc, pgerr.UniqueViolation) and diag.constraint_name in _UNIQUE_MESSAGES:
                field, message = _UNIQUE_MESSAGES[diag.constraint_name]
            if isinstance(exc, pgerr.InsufficientPrivilege):
                message = "You are not allowed to perform this operation"
            return JSONResponse(status_code=status, content=error_body(
                code, message, field=field, source="database",
                hint=diag.message_hint if isinstance(exc, pgerr.RaiseException) else None))
    if isinstance(exc, psycopg.DataError) and diag.sqlstate is None:
        # raised by psycopg itself while adapting a parameter, before anything reached the server:
        # bad input, not a server fault (e.g. U+0000, which PostgreSQL text cannot hold)
        message = ("Text must not contain NUL (U+0000) characters" if "NUL" in str(exc)
                   else "A value in the request cannot be stored")
        return JSONResponse(status_code=422, content=error_body("invalid_value", message, source="api"))
    # anything else: log it (no parameters - they may contain personal data), answer generically
    log.error("unhandled database error %s: %s", diag.sqlstate, diag.message_primary)
    return JSONResponse(status_code=500, content=error_body("database_error", "Internal database error",
                                                             source="database"))


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        errs = exc.errors()
        details = [{"field": ".".join(str(p) for p in e["loc"] if p not in ("body", "query", "path", "form")),
                    "message": e["msg"]} for e in errs]
        first = details[0] if details else {"field": None, "message": "Invalid request"}
        return JSONResponse(status_code=422, content=error_body(
            "validation_error", first["message"], field=first["field"] or None, source="api", details=details))

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException):
        code = _HTTP_CODES.get(exc.status_code, "error")
        return JSONResponse(status_code=exc.status_code, headers=getattr(exc, "headers", None),
                            content=error_body(code, str(exc.detail), source="api"))

    @app.exception_handler(ApiError)
    async def _api(_: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code,
                            content=error_body(exc.code, exc.message, field=exc.field, source="api"))

    @app.exception_handler(psycopg.Error)
    async def _pg(_: Request, exc: psycopg.Error):
        return _db_error(exc)
