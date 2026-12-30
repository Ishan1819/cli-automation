from datetime import date, datetime, time

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AppointmentCreate(BaseModel):
    doctor_id: int = Field(gt=0)
    appointment_date: date
    start_time: time
    reason: str | None = Field(default=None, max_length=255)

    @field_validator("start_time")
    @classmethod
    def require_local_time(cls, value: time) -> time:
        if value.utcoffset() is not None:
            raise ValueError("start_time must be a local time without a timezone offset")
        return value


class AppointmentReschedule(BaseModel):
    appointment_date: date
    start_time: time

    @field_validator("start_time")
    @classmethod
    def require_local_time(cls, value: time) -> time:
        if value.utcoffset() is not None:
            raise ValueError("start_time must be a local time without a timezone offset")
        return value


class AppointmentResponse(BaseModel):
    id: int
    patient_id: int
    doctor_id: int
    appointment_date: date
    start_time: time
    status: str
    token_no: int | None
    reason: str | None
    checked_in_at: datetime | None
    cancelled_at: datetime | None
    created_at: datetime
    patient_name: str | None = None
    is_new_patient: bool | None = None

    model_config = ConfigDict(from_attributes=True)


class WaitlistJoin(BaseModel):
    doctor_id: int = Field(gt=0)
    preferred_date: date


class WaitlistResponse(BaseModel):
    id: int
    patient_id: int
    doctor_id: int
    preferred_date: date
    status: str
    queue_position: int | None
    notified_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DoctorQueueEntry(BaseModel):
    appointment_id: int
    patient_id: int
    patient_name: str
    appointment_date: date
    start_time: time
    token_no: int
    checked_in_at: datetime
    status: str


class PatientQueueEntry(BaseModel):
    appointment_id: int
    doctor_id: int
    doctor_name: str
    appointment_date: date
    start_time: time
    token_no: int
    queue_position: int
    patients_ahead: int
    status: str
