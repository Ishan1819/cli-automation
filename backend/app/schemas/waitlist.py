from datetime import time
from pydantic import BaseModel, Field


class WaitlistJoin(BaseModel):
    doctor_id: int | None = None
    duration_minutes: int = Field(default=30, ge=5, le=240)
    preferred_start_time: time | None = None
    preferred_end_time: time | None = None
    priority: int = Field(default=100, ge=1, le=1000)
