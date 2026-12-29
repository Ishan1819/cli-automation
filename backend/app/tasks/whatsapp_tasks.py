from datetime import datetime, timedelta
from urllib.parse import urlencode

from fastapi import HTTPException
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.phone import normalize_phone
from app.database.connection import SessionLocal
from app.models.appointment_notifications import AppointmentNotification
from app.models.consultation import Consultation
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.scheduling import Appointment
from app.models.user import User
from app.services.appointment_notifications import create_feedback_token
from app.services.whatsapp_service import (
    WhatsAppConfigurationError,
    WhatsAppDeliveryUnavailable,
    public_frontend_url,
    send_whatsapp_message,
)
from app.tasks.whatsapp_celery_app import app


MAX_DELIVERY_ATTEMPTS = 5


@app.task
def process_due_appointment_notifications():
    db = SessionLocal()
    sent = []
    try:
        now = datetime.now()
        notification_ids = db.scalars(
            select(AppointmentNotification.id)
            .where(
                AppointmentNotification.status.in_(("scheduled", "retrying")),
                AppointmentNotification.scheduled_for <= now,
            )
            .order_by(AppointmentNotification.scheduled_for, AppointmentNotification.id)
            .limit(100)
        ).all()

        for notification_id in notification_ids:
            claimed = db.execute(
                update(AppointmentNotification)
                .where(
                    AppointmentNotification.id == notification_id,
                    AppointmentNotification.status.in_(("scheduled", "retrying")),
                )
                .values(
                    status="sending",
                    attempts=AppointmentNotification.attempts + 1,
                )
            )
            db.commit()
            if claimed.rowcount != 1:
                continue
            notification = db.get(AppointmentNotification, notification_id)
            if not notification:
                continue
            result = _send_notification(db, notification, now)
            sent.append({"notification_id": notification_id, "status": result})
        return {"processed": sent}
    finally:
        db.close()


def _send_notification(
    db,
    notification: AppointmentNotification,
    now: datetime,
) -> str:
    appointment = db.get(Appointment, notification.appointment_id)
    if not appointment:
        return _finish(notification, db, "failed", "Appointment no longer exists")

    if notification.notification_type == "feedback":
        if appointment.status != "completed":
            return _finish(notification, db, "cancelled", None)
    elif appointment.cancelled_at or appointment.status.casefold() in {
        "cancelled",
        "canceled",
        "completed",
        "no_show",
    }:
        return _finish(notification, db, "cancelled", None)

    patient = db.get(PatientProfile, appointment.patient_id)
    patient_user = db.get(User, patient.user_id) if patient else None
    doctor = db.get(DoctorProfile, appointment.doctor_id)
    doctor_user = db.get(User, doctor.user_id) if doctor else None
    phone = normalize_phone(patient_user.phone) if patient_user and patient_user.phone else None
    if not patient_user or not patient_user.is_active or not doctor_user or not phone:
        return _finish(notification, db, "failed", "Patient or doctor WhatsApp details are unavailable")

    settings = get_settings()
    date_text = appointment.appointment_date.strftime("%B %d, %Y")
    time_text = appointment.start_time.strftime("%I:%M %p")
    variables: dict[str, str]
    if notification.notification_type == "booking_confirmation":
        content_sid = settings.twilio_whatsapp_booking_template_sid
        variables = {
            "1": patient_user.full_name,
            "2": doctor_user.full_name,
            "3": date_text,
            "4": time_text,
            "5": str(appointment.id),
        }
    elif notification.notification_type in {"reminder_3h", "reminder_30m"}:
        content_sid = settings.twilio_whatsapp_reminder_template_sid
        reminder_time = "3 hours" if notification.notification_type == "reminder_3h" else "30 minutes"
        variables = {
            "1": patient_user.full_name,
            "2": doctor_user.full_name,
            "3": date_text,
            "4": time_text,
            "5": reminder_time,
        }
    elif notification.notification_type == "feedback":
        content_sid = settings.twilio_whatsapp_feedback_template_sid
        consultation = db.scalar(
            select(Consultation).where(Consultation.appointment_id == appointment.id)
        )
        if not consultation or not consultation.ended_at:
            return _finish(notification, db, "failed", "Completed consultation details are unavailable")
        token = create_feedback_token(appointment.id)
        feedback_url = (
            f"{public_frontend_url()}/#feedback?"
            f"{urlencode({'token': token})}"
        )
        variables = {
            "1": patient_user.full_name,
            "2": doctor_user.full_name,
            "3": feedback_url,
        }
    else:
        return _finish(notification, db, "failed", "Unknown appointment notification type")

    if not content_sid:
        return _finish(notification, db, "failed", "The required approved WhatsApp template is not configured")

    try:
        result = send_whatsapp_message(
            f"whatsapp:{phone}",
            content_sid=content_sid,
            content_variables=variables,
        )
    except (WhatsAppConfigurationError, ValueError, HTTPException) as exc:
        return _finish(notification, db, "failed", str(exc))
    except WhatsAppDeliveryUnavailable:
        if notification.attempts >= MAX_DELIVERY_ATTEMPTS:
            return _finish(notification, db, "failed", "Twilio delivery failed after retry attempts")
        notification.status = "retrying"
        notification.scheduled_for = now + timedelta(minutes=5)
        notification.last_error = "Twilio delivery failed"
        db.commit()
        return "retrying"

    notification.status = "sent"
    notification.sent_at = now
    notification.provider_sid = getattr(result, "sid", None)
    notification.last_error = None
    db.commit()
    return "sent"


def _finish(
    notification: AppointmentNotification,
    db,
    status: str,
    error: str | None,
) -> str:
    notification.status = status
    notification.last_error = error
    db.commit()
    return status
