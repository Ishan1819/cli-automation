from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.models.clinic_management import Appointment, Reminder
from app.tasks.celery_app import app


def schedule_appointment_reminders(db: Session, appointment: Appointment) -> Reminder:
    settings = get_settings()
    scheduled_for = appointment.scheduled_start - timedelta(hours=settings.reminder_hours_before)
    db.add(Reminder(
        clinic_id=appointment.clinic_id,
        patient_id=appointment.patient_id,
        appointment_id=appointment.id,
        reminder_type="appointment_upcoming",
        channel="email",
        scheduled_for=scheduled_for,
        status="scheduled",
    ))
    db.flush()
    db.add(Reminder(
        clinic_id=appointment.clinic_id,
        patient_id=appointment.patient_id,
        appointment_id=appointment.id,
        reminder_type="appointment_one_hour_before",
        channel="email",
        scheduled_for=appointment.scheduled_start - timedelta(
            hours=settings.reminder_one_hour_before
        ),
        status="scheduled",
    ))
    db.flush()

    confirmation_reminder = Reminder(
        clinic_id=appointment.clinic_id,
        patient_id=appointment.patient_id,
        appointment_id=appointment.id,
        reminder_type="appointment_confirmation",
        channel="email",
        scheduled_for=datetime.utcnow() + timedelta(minutes=5),
        status="scheduled",
    )
    db.add(confirmation_reminder)
    db.flush()
    return confirmation_reminder


def schedule_follow_up_reminder(db: Session, appointment: Appointment,
                                follow_up_datetime: datetime) -> None:
    db.add(Reminder(
        clinic_id=appointment.clinic_id,
        patient_id=appointment.patient_id,
        appointment_id=appointment.id,
        reminder_type="follow_up",
        channel="email",
        scheduled_for=follow_up_datetime,
        status="scheduled",
    ))
    db.flush()
