from datetime import date, datetime, time

from pydantic import BaseModel, ConfigDict, Field


class ConsultationComplete(BaseModel):
    notes: str | None = None
    diagnosis: str | None = Field(default=None, max_length=255)
    lab_recommendations: str | None = None
    follow_up_date: date | None = None


class ConsultationResponse(BaseModel):
    id: int
    appointment_id: int
    patient_id: int
    doctor_id: int
    notes: str | None
    diagnosis: str | None
    lab_recommendations: str | None
    follow_up_date: date | None
    started_at: datetime
    ended_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PrescriptionHistoryEntry(BaseModel):
    prescription_id: int
    medicine_name: str
    strength: str | None
    dosage: str
    duration_days: int | None
    instructions: str | None
    status: str


class ConsultationHistoryEntry(BaseModel):
    id: int
    appointment_id: int
    patient_id: int
    doctor_id: int
    appointment_date: date
    start_time: time
    notes: str | None
    diagnosis: str | None
    lab_recommendations: str | None
    follow_up_date: date | None
    started_at: datetime
    ended_at: datetime
    created_at: datetime
    prescriptions: list[PrescriptionHistoryEntry] = Field(default_factory=list)
