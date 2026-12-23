from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User
from app.models.clinic_management import Reminder


router = APIRouter(prefix="/reminders", tags=["Reminders"])


@router.get("/my")
def my_reminders(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    from app.models.clinic_management import Patient
    patient = db.scalar(
        select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id)
    )
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    reminders = db.scalars(
        select(Reminder).where(
            Reminder.clinic_id == user.clinic_id,
            Reminder.patient_id == patient.id,
        ).order_by(Reminder.scheduled_for.desc()).limit(100)
    ).all()
    return [
        {"id": item.id, "appointment_id": item.appointment_id,
         "reminder_type": item.reminder_type, "channel": item.channel,
         "scheduled_for": item.scheduled_for, "status": item.status,
         "attempts": item.attempts, "last_error": item.last_error,
         "sent_at": item.sent_at}
        for item in reminders
    ]


@router.get("/stats")
def reminder_stats(user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    reminders = db.scalars(
        select(Reminder).where(Reminder.clinic_id == user.clinic_id)
    ).all()
    return {
        "total": len(reminders),
        "sent": len([item for item in reminders if item.status == "sent"]),
        "scheduled": len([item for item in reminders if item.status in ("scheduled", "queued", "retrying")]),
        "failed": len([item for item in reminders if item.status == "failed"]),
        "cancelled": len([item for item in reminders if item.status == "cancelled"]),
    }
