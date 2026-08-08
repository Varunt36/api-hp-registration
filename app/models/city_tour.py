"""Berlin City Tour booking input.

Thinner than RegistrationInput: one email and phone for the whole party,
and each attendee is a name only — no DOB, gender, or per-person email.
"""
import re
from typing import List

from pydantic import BaseModel, EmailStr, field_validator

from app.models.registration import _COUNTRY_CODE_REGEX, validate_safe_text

# Mirrored by the member_count/member_index CHECKs in sql/city_tour.sql.
# Change both together, or a payment succeeds and the booking insert fails.
MAX_ATTENDEES = 5

# E.164, matching the CHECK on city_tour_registrations.phone.
_E164_REGEX = re.compile(r"^\+[1-9][0-9]{6,14}$")


class CityTourMemberInput(BaseModel):
    full_name: str

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not 1 <= len(v) <= 100:
            raise ValueError("Full name must be 1-100 characters")
        return validate_safe_text(v, "Full name")


class CityTourInput(BaseModel):
    email: EmailStr
    country: str
    phone: str
    terms_accepted: bool
    members: List[CityTourMemberInput]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        # The DB enforces `email = lower(email)`.
        return v.strip().lower()

    @field_validator("country")
    @classmethod
    def validate_country(cls, v: str) -> str:
        v = v.strip().upper()
        if not _COUNTRY_CODE_REGEX.match(v):
            raise ValueError("Country must be a 2-letter ISO code")
        return v

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        # The form lets people type "+49 176 1234567"; the DB wants E.164.
        compact = re.sub(r"[\s\-()]", "", v.strip())
        if not _E164_REGEX.match(compact):
            raise ValueError("Phone must include the country dial code, e.g. +49 176 1234567")
        return compact

    @field_validator("terms_accepted")
    @classmethod
    def validate_terms(cls, v: bool) -> bool:
        if not v:
            raise ValueError("Terms must be accepted")
        return v

    @field_validator("members")
    @classmethod
    def validate_members_count(cls, v: List[CityTourMemberInput]) -> List[CityTourMemberInput]:
        if not 1 <= len(v) <= MAX_ATTENDEES:
            raise ValueError(f"Between 1 and {MAX_ATTENDEES} attendees per booking")
        return v
