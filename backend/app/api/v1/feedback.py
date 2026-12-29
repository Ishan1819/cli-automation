from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import get_db
from app.models.appointment_notifications import AppointmentFeedback
from app.models.scheduling import Appointment
from app.schemas.feedback import AppointmentFeedbackCreate


router = APIRouter(tags=["Appointment feedback"])


@router.post("/feedback", status_code=201)
def submit_appointment_feedback(
    payload: AppointmentFeedbackCreate,
    db: Session = Depends(get_db),
):
    try:
        claims = jwt.decode(
            payload.token,
            get_settings().secret_key,
            algorithms=["HS256"],
        )
    except JWTError as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired feedback link") from exc

    appointment_id = claims.get("appointment_id")
    if claims.get("purpose") != "appointment_feedback" or not isinstance(appointment_id, int):
        raise HTTPException(status_code=401, detail="Invalid or expired feedback link")

    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.status != "completed":
        raise HTTPException(status_code=404, detail="Completed appointment not found")
    existing = db.scalar(
        select(AppointmentFeedback.id).where(
            AppointmentFeedback.appointment_id == appointment.id
        )
    )
    if existing:
        raise HTTPException(status_code=409, detail="Feedback has already been submitted")

    db.add(
        AppointmentFeedback(
            appointment_id=appointment.id,
            rating=payload.rating,
            comment=payload.comment.strip() if payload.comment and payload.comment.strip() else None,
            submitted_at=datetime.now(),
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Feedback has already been submitted") from exc
    return {"message": "Thank you for sharing your feedback."}
