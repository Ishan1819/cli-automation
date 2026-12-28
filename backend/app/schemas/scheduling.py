from datetime import date, datetime, time

from pydantic import BaseModel, Field, model_validator


class DoctorScheduleInput(BaseModel):
    weekday: int = Field(ge=0, le=6, description="Monday is 0 and Sunday is 6")
    start_time: time
    end_time: time
    slot_minutes: int = Field(gt=0, le=240)
    is_active: bool = True

    @model_validator(mode="after")
    def end_after_start(self):
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class DoctorSchedulesUpdate(BaseModel):
    schedules: list[DoctorScheduleInput]


class DoctorScheduleResponse(DoctorScheduleInput):
    id: int
    doctor_id: int
    created_at: datetime


class DoctorLeaveInput(BaseModel):
    leave_date: date
    reason: str | None = Field(default=None, max_length=255)


class DoctorLeaveResponse(DoctorLeaveInput):
    id: int
    doctor_id: int
    created_at: datetime


class DoctorSlotsResponse(BaseModel):
    doctor_id: int
    date: date
    slots: list[str]
