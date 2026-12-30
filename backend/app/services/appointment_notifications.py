from datetime import datetime, timedelta, timezone

from jose import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.appointment_notifications import AppointmentNotification
from app.models.scheduling import Appointment


def schedule_appointment_notifications(
    db: Session,
    appointment: Appointment,
    include_confirmation: bool = True,
) -> None:
    now = datetime.now()
    starts_at = datetime.combine(appointment.appointment_date, appointment.start_time)
    scheduled_messages = [
        ("reminder_3h", starts_at - timedelta(hours=3)),
        ("reminder_30m", starts_at - timedelta(minutes=30)),
    ]
    if include_confirmation:
        scheduled_messages.append(("booking_confirmation", now))
    for notification_type, scheduled_for in scheduled_messages:
        if notification_type != "booking_confirmation" and scheduled_for <= now:
            continue
        db.add(
            AppointmentNotification(
                appointment_id=appointment.id,
                notification_type=notification_type,
                scheduled_for=scheduled_for,
                status="scheduled",
                attempts=0,
                created_at=now,
            )
        )


def reschedule_appointment_notifications(db: Session, appointment: Appointment) -> None:
    now = datetime.now()
    starts_at = datetime.combine(appointment.appointment_date, appointment.start_time)
    reminders = {
        "reminder_3h": starts_at - timedelta(hours=3),
        "reminder_30m": starts_at - timedelta(minutes=30),
    }
    for notification_type, scheduled_for in reminders.items():
        notification = db.scalar(
            select(AppointmentNotification).where(
                AppointmentNotification.appointment_id == appointment.id,
                AppointmentNotification.notification_type == notification_type,
            )
        )
        if notification is None:
            if scheduled_for > now:
                db.add(AppointmentNotification(
                    appointment_id=appointment.id,
                    notification_type=notification_type,
                    scheduled_for=scheduled_for,
                    status="scheduled",
                    attempts=0,
                    created_at=now,
                ))
            continue
        notification.scheduled_for = scheduled_for
        if scheduled_for > now:
            notification.status = "scheduled"
            notification.attempts = 0
            notification.last_error = None
            notification.sent_at = None
        else:
            notification.status = "cancelled"


def schedule_feedback_notification(db: Session, appointment: Appointment) -> None:
    db.add(
        AppointmentNotification(
            appointment_id=appointment.id,
            notification_type="feedback",
            scheduled_for=datetime.now(),
            status="scheduled",
            attempts=0,
            created_at=datetime.now(),
        )
    )


def cancel_pending_appointment_notifications(db: Session, appointment_id: int) -> None:
    pending = db.scalars(
        select(AppointmentNotification).where(
            AppointmentNotification.appointment_id == appointment_id,
            AppointmentNotification.status.in_(("scheduled", "queued", "retrying")),
        )
    ).all()
    for notification in pending:
        notification.status = "cancelled"


def create_feedback_token(appointment_id: int) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "appointment_id": appointment_id,
            "purpose": "appointment_feedback",
            "exp": now + timedelta(days=30),
        },
        settings.secret_key,
        algorithm="HS256",
    )
