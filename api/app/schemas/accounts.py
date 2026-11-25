"""Account requests: public client sign-up and admin-managed lawyer / admin accounts (layer 2)."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import EmailStr, Field, StringConstraints, field_validator, model_validator

from .common import BarId, Name, Phone, Pincode, ShortText, StrictModel
from .enums import ClientType, Specialization

USERNAME_RE = r"^[a-z0-9][a-z0-9._-]{2,59}$"
Username = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=USERNAME_RE)]

PASSWORD_RULES = ("at least 10 characters, with an upper-case letter, a lower-case letter, a digit and a symbol")


def check_password_policy(pw: str) -> str:
    """Same policy as the Zod schema in web/src/lib/schemas.ts."""
    problems = []
    if len(pw) < 10:
        problems.append("at least 10 characters")
    if not re.search(r"[A-Z]", pw):
        problems.append("an upper-case letter")
    if not re.search(r"[a-z]", pw):
        problems.append("a lower-case letter")
    if not re.search(r"\d", pw):
        problems.append("a digit")
    if not re.search(r"[^A-Za-z0-9]", pw):
        problems.append("a symbol")
    if len(pw) > 128:
        problems.append("at most 128 characters")
    if problems:
        raise ValueError("Password needs " + ", ".join(problems))
    return pw


Password = Annotated[str, Field(min_length=1, max_length=128, description=PASSWORD_RULES)]


class _PasswordPair(StrictModel):
    password: Password
    password_confirm: str = Field(max_length=128)

    @field_validator("password")
    @classmethod
    def _policy(cls, v: str) -> str:
        return check_password_policy(v)

    @model_validator(mode="after")
    def _match(self):
        if self.password != self.password_confirm:
            raise ValueError("Passwords do not match")
        return self


class RegisterIn(_PasswordPair):
    """Public self-registration - always creates a *client* account."""
    client_type: ClientType
    fname: Name = Field(description="First name, or the company name for Corporate clients")
    lname: Name | None = Field(None, max_length=60)
    email: EmailStr
    phone: Phone
    street: ShortText
    city: Name
    pincode: Pincode
    username: Username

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
        return self


class LawyerCreateIn(_PasswordPair):
    username: Username
    bar_id: BarId
    fname: Name
    lname: Name
    email: EmailStr
    phone: Phone
    enrollment_date: date
    hourly_rate: Annotated[Decimal, Field(gt=0, le=100000, max_digits=8, decimal_places=2)]
    supervisor_id: int | None = Field(None, gt=0)
    specializations: list[Specialization] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def _bar_year(self):
        if int(self.bar_id[-4:]) != self.enrollment_date.year:
            raise ValueError("The bar id year must match the enrollment year (e.g. KAR/1234/2015 for 2015)")
        if len(set(self.specializations)) != len(self.specializations):
            raise ValueError("Duplicate specializations")
        return self


class AdminCreateIn(_PasswordPair):
    username: Username


class PasswordResetIn(_PasswordPair):
    pass


class ActiveIn(StrictModel):
    is_active: bool
