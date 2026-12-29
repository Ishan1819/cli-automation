from pydantic import BaseModel, Field


class AppointmentFeedbackCreate(BaseModel):
    token: str = Field(min_length=20, max_length=2048)
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)
