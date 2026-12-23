from datetime import date, datetime
from pydantic import BaseModel, Field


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
    duration_minutes: int = Field(default=30, ge=5, le=240)
    reason: str | None = Field(default=None, max_length=2000)


class AppointmentReschedule(BaseModel):
    scheduled_start: datetime
    duration_minutes: int = Field(default=30, ge=5, le=240)


class VisitCreate(BaseModel):
    patient_id: int
    appointment_id: int | None = None
    visit_datetime: datetime | None = None
    symptoms: str | None = None
    diagnoses: str | None = None
    prescriptions: str | None = None
    follow_up_instructions: str | None = None
    follow_up_datetime: datetime | None = None
    consultation_notes: str | None = None
