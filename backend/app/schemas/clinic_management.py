from datetime import date, datetime
from pydantic import BaseModel, Field, field_validator


class PatientUpdate(BaseModel):
    date_of_birth: date | None = None
    phone: str | None = Field(default=None, max_length=30)
    gender: str | None = Field(default=None, max_length=30)
    address: str | None = None
    emergency_contact: str | None = Field(default=None, max_length=200)


class AppointmentCreate(BaseModel):
    patient_id: int
    doctor_id: int
    scheduled_start: datetime
    duration_minutes: int = Field(default=15, ge=5, le=240)
    reason: str | None = Field(default=None, max_length=2000)
    add_to_calendar: bool = Field(default=False)


class AppointmentReschedule(BaseModel):
    scheduled_start: datetime
    duration_minutes: int = Field(default=15, ge=5, le=240)


class AppointmentCancellation(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class LateAppointmentRebook(BaseModel):
    scheduled_start: datetime
    patient_confirmed: bool
    reason: str | None = Field(default=None, max_length=2000)


class VisitCreate(BaseModel):
    patient_id: int
    appointment_id: int | None = None
    visit_datetime: datetime | None = None
    title: str = Field(..., min_length=1, max_length=200)
    symptoms: str | None = None
    diagnoses: str | None = None
    prescriptions: str | None = None
    follow_up_instructions: str | None = None
    follow_up_datetime: datetime | None = None
    consultation_notes: str | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        title = value.strip()
        if not title:
            raise ValueError("Visit title cannot be blank")
        return title


class VisitUpdate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    consultation_notes: str

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, value: str) -> str:
        title = value.strip()
        if not title:
            raise ValueError("Visit title cannot be blank")
        return title
