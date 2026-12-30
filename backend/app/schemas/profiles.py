import re
from datetime import date, datetime, time
from decimal import Decimal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


class PatientCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=8, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    email: EmailStr | None = None
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=20)
    blood_group: str | None = Field(default=None, max_length=5)
    address: str | None = None
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = Field(default=None, max_length=20)


class PatientUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, min_length=8, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    email: EmailStr | None = None
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=20)
    blood_group: str | None = Field(default=None, max_length=5)
    address: str | None = None
    emergency_contact_name: str | None = Field(default=None, max_length=120)
    emergency_contact_phone: str | None = Field(default=None, max_length=20)


class PatientResponse(BaseModel):
    id: int
    user_id: int
    full_name: str
    email: str | None
    phone: str | None
    date_of_birth: date | None
    gender: str | None
    blood_group: str | None
    address: str | None
    emergency_contact_name: str | None
    emergency_contact_phone: str | None
    is_active: bool
    created_at: datetime


class DoctorCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    password: str = Field(min_length=8, max_length=72)
    specialty: str = Field(min_length=1, max_length=100)
    qualification: str | None = Field(default=None, max_length=255)
    experience_years: int | None = Field(default=None, ge=0)
    consultation_fee: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    room_no: str | None = Field(default=None, max_length=20)
    is_active: bool = True


_OPENING_HOURS_12_HOUR = re.compile(r"^\s*\d{1,2}:\d{2}\s*[AP]M\s*-\s*\d{1,2}:\d{2}\s*[AP]M\s*$", re.IGNORECASE)
_OPENING_HOURS_24_HOUR = re.compile(r"^\s*\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}\s*$")


def _normalize_opening_hours(value: str | None) -> str | None:
    if value is None:
        return value
    value = value.strip()
    if not value:
        return None
    if not (_OPENING_HOURS_12_HOUR.match(value) or _OPENING_HOURS_24_HOUR.match(value)):
        raise ValueError("Working hours must look like 9:00 AM - 6:00 PM or 09:00-18:00")
    return value


class DoctorUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    password: str | None = Field(default=None, min_length=8, max_length=72)
    specialty: str | None = Field(default=None, min_length=1, max_length=100)
    qualification: str | None = Field(default=None, max_length=255)
    opening_hours: str | None = Field(default=None, max_length=100)
    experience_years: int | None = Field(default=None, ge=0)
    consultation_fee: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    room_no: str | None = Field(default=None, max_length=20)
    is_active: bool | None = None

    @field_validator("opening_hours")
    @classmethod
    def validate_opening_hours(cls, value: str | None) -> str | None:
        return _normalize_opening_hours(value)


class DoctorProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, min_length=8, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    password: str | None = Field(default=None, min_length=8, max_length=72)
    specialty: str | None = Field(default=None, min_length=1, max_length=100)
    qualification: str | None = Field(default=None, max_length=255)
    opening_hours: str | None = Field(default=None, max_length=100)
    experience_years: int | None = Field(default=None, ge=0)
    consultation_fee: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    room_no: str | None = Field(default=None, max_length=20)

    @field_validator("opening_hours")
    @classmethod
    def validate_opening_hours(cls, value: str | None) -> str | None:
        return _normalize_opening_hours(value)


class DoctorResponse(BaseModel):
    id: int
    user_id: int
    full_name: str
    email: str | None
    phone: str | None
    profile_picture: str | None
    specialty: str
    qualification: str | None
    opening_hours: str | None
    experience_years: int | None
    consultation_fee: Decimal
    room_no: str | None
    is_active: bool
    created_at: datetime


class DoctorDirectoryResponse(BaseModel):
    id: int
    user_id: int
    full_name: str
    specialty: str
    qualification: str | None
    consultation_fee: Decimal


class StaffCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    staff_role: str = Field(min_length=1, max_length=30)
    password: str | None = Field(default=None, min_length=8, max_length=72)
    joined_on: date | None = None
    is_active: bool = True

    @model_validator(mode="after")
    def pharmacist_needs_login_credentials(self):
        if self.staff_role.casefold() == "pharmacist" and (not self.email or not self.password):
            raise ValueError("Pharmacists need an email and password to sign in")
        return self


class StaffUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    staff_role: str | None = Field(default=None, min_length=1, max_length=30)
    password: str | None = Field(default=None, min_length=8, max_length=72)
    joined_on: date | None = None
    is_active: bool | None = None


class StaffResponse(BaseModel):
    id: int
    user_id: int
    full_name: str
    email: str | None
    phone: str | None
    staff_role: str
    joined_on: date | None
    is_active: bool
    created_at: datetime


class ClinicSettingsUpdate(BaseModel):
    clinic_name: str = Field(min_length=1, max_length=150)
    address: str | None = None
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ()-]+$")
    opening_time: time
    closing_time: time
    default_slot_minutes: int = Field(ge=1, le=240)
    reminders_enabled: bool
    walkin_enabled: bool


class ClinicSettingsResponse(ClinicSettingsUpdate):
    id: int
    created_at: datetime
