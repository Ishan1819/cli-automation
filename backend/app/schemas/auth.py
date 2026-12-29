from datetime import date
from decimal import Decimal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.core.phone import normalize_phone


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class SendOtpRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=20, pattern=r"^\+?[0-9 ()-]+$")

    @field_validator("phone")
    @classmethod
    def require_country_code(cls, value: str) -> str:
        normalized = normalize_phone(value)
        if not normalized:
            raise ValueError("Phone number must include its country code, such as +919000000000")
        return normalized


class VerifyOtpRequest(SendOtpRequest):
    code: str = Field(pattern=r"^\d{6}$")


class PatientSignupRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    date_of_birth: date
    gender: str = Field(min_length=1, max_length=20)
    blood_group: str | None = Field(default=None, max_length=5)

    @field_validator("phone")
    @classmethod
    def require_country_code(cls, value: str) -> str:
        normalized = normalize_phone(value)
        if not normalized:
            raise ValueError("Phone number must include its country code, such as +919000000000")
        return normalized

    @model_validator(mode="after")
    def date_of_birth_is_not_in_future(self):
        if self.date_of_birth > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return self


class DoctorSignupRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    specialty: str = Field(min_length=1, max_length=100)
    qualification: str | None = Field(default=None, max_length=255)
    experience_start_year: int = Field(ge=1900)
    consultation_fee: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    room_no: str | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def experience_start_year_is_not_in_future(self):
        if self.experience_start_year > date.today().year:
            raise ValueError("Experience start year cannot be in the future")
        return self


class PharmacistSignupRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    joined_on: date | None = None


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=200)


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: int
    role: str


class UserResponse(BaseModel):
    id: int
    full_name: str
    email: str | None
    phone: str | None
    role: str
