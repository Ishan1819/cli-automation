from datetime import time
from typing import Literal
from pydantic import BaseModel, Field


class WaitlistJoin(BaseModel):
    doctor_id: int | None = None
    duration_minutes: int = Field(default=15, ge=5, le=240)
    preferred_start_time: time | None = None
    preferred_end_time: time | None = None
    priority: int = Field(default=100, ge=1, le=1000)


class WaitlistEmailResponse(BaseModel):
    token: str = Field(min_length=32, max_length=128)
    action: Literal["accept", "decline"]
