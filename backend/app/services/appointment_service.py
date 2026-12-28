import logging
import smtplib
from datetime import datetime, time
from fastapi import HTTPException, status
from sqlalchemy import and_, select, update
from sqlalchemy.orm import Session
from app.models.clinic import Clinic, User
from app.core.config import get_settings
from app.integrations.email_service import send_email
from app.models.clinic_management import Appointment, Patient, WaitlistOffer
from app.services.reminder_service import schedule_appointment_reminders

logger = logging.getLogger(__name__)

SLOT_INTERVAL_MINUTES = 15
DEFAULT_APPOINTMENT_DURATION_MINUTES = 15
CLINIC_OPEN_TIME = time(8, 0)
CLINIC_CLOSE_TIME = time(18, 0)
BOOKING_STATUSES = ("scheduled", "confirmed")
OCCUPYING_STATUSES = (
    "scheduled", "confirmed", "checked_in", "in_progress", "completed", "no_show",
)


def configured_clinic_breaks() -> list[tuple[time, time]]:
    breaks = []
    for break_period in get_settings().clinic_breaks.split(","):
        if not break_period.strip():
            continue
        try:
            break_start_value, break_end_value = break_period.strip().split("-", maxsplit=1)
            break_start = time.fromisoformat(break_start_value.strip())
            break_end = time.fromisoformat(break_end_value.strip())
        except ValueError as exc:
            raise RuntimeError("CLINIC_BREAKS must contain comma-separated HH:MM-HH:MM ranges") from exc
        if break_start >= break_end:
            raise RuntimeError("CLINIC_BREAKS ranges must have an end time after their start time")
        breaks.append((break_start, break_end))
    return breaks


def lock_doctor_schedule(db: Session, clinic_id: int, doctor_id: int) -> None:
    db.execute(
        update(User)
        .where(
            User.id == doctor_id,
            User.clinic_id == clinic_id,
            User.role == "doctor",
        )
        .values(is_active=User.is_active)
    )


def lock_patient_schedule(db: Session, clinic_id: int, patient_id: int) -> None:
    db.execute(
        update(Patient)
        .where(Patient.id == patient_id, Patient.clinic_id == clinic_id)
        .values(user_id=Patient.user_id)
    )


def validate_patient_slot(
    db: Session,
    clinic_id: int,
    patient_id: int,
    start: datetime,
    end: datetime,
    exclude_id: int | None = None,
) -> None:
    query = select(Appointment).where(
        Appointment.clinic_id == clinic_id,
        Appointment.patient_id == patient_id,
        Appointment.status.in_(OCCUPYING_STATUSES),
        Appointment.scheduled_start < end,
        Appointment.scheduled_end > start,
    )
    if exclude_id:
        query = query.where(Appointment.id != exclude_id)
    if db.scalar(query):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This patient already has an appointment during that time",
        )


def finalize_appointment(db: Session, appointment: Appointment, email_sender=None) -> dict:
    email_sender = email_sender or send_email
    confirmation_reminder = schedule_appointment_reminders(db, appointment)
    db.commit()
    db.refresh(appointment)

    patient = db.get(Patient, appointment.patient_id)
    patient_user = db.get(User, patient.user_id) if patient else None
    doctor = db.get(User, appointment.doctor_id)
    clinic = db.get(Clinic, appointment.clinic_id)
    if not patient_user or not doctor or not clinic:
        raise HTTPException(status_code=500, detail="Unable to prepare appointment confirmation")

    appointment_time = appointment.scheduled_start.strftime("%A, %B %d, %Y at %I:%M %p")
    subject = f"Appointment confirmed - {clinic.name}"
    body = (
        f"Hello {patient_user.full_name},\n\n"
        f"Your appointment at {clinic.name} is confirmed.\n"
        f"Doctor: {doctor.full_name}\n"
        f"Date and time: {appointment_time}\n"
        f"Duration: {appointment.duration_minutes} minutes\n\n"
        "If you need to change your appointment, please contact the clinic."
    )
    try:
        email_sender(patient_user.email, subject, body)
        confirmation_reminder.status = "sent"
        confirmation_reminder.attempts = 1
        confirmation_reminder.sent_at = datetime.utcnow()
        confirmation_reminder.last_error = None
        db.commit()
        email_status = "sent"
    except (RuntimeError, smtplib.SMTPException, OSError) as exc:
        confirmation_reminder.attempts = 1
        confirmation_reminder.last_error = type(exc).__name__
        db.commit()
        logger.error(
            "Appointment confirmation email delivery failed "
            "(appointment_id=%s, error_type=%s, smtp_code=%s)",
            appointment.id,
            type(exc).__name__,
            getattr(exc, "smtp_code", None),
        )
        email_status = "pending_retry"

    from app.services.google_calendar_service import queue_appointment_calendar_sync
    calendar_status = "not_requested"
    if appointment.google_calendar_consent:
        calendar_status = queue_appointment_calendar_sync(db, appointment)
        if calendar_status == "synced":
            calendar_subject = f"Appointment added to Google Calendar - {clinic.name}"
            calendar_body = (
                f"Hello {patient_user.full_name},\n\n"
                f"Your appointment at {clinic.name} has been added to your Google Calendar.\n"
                f"Doctor: {doctor.full_name}\n"
                f"Date and time: {appointment_time}\n"
                f"Duration: {appointment.duration_minutes} minutes\n\n"
                "The event has been created on your primary Google Calendar.\n\n"
                "If you did not request this, please contact the clinic."
            )
            try:
                email_sender(patient_user.email, calendar_subject, calendar_body)
            except (RuntimeError, smtplib.SMTPException, OSError) as exc:
                logger.error(
                    "Google Calendar addition email delivery failed "
                    "(appointment_id=%s, error_type=%s)",
                    appointment.id,
                    type(exc).__name__,
                )
    return {
        "confirmation_email_status": email_status,
        "google_calendar_status": calendar_status,
        "google_calendar_consent": appointment.google_calendar_consent,
    }


def ensure_doctor(db: Session, clinic_id: int, doctor_id: int) -> None:
    doctor = db.get(User, doctor_id)
    if not doctor or doctor.clinic_id != clinic_id or doctor.role != "doctor" or not doctor.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor not found")


def ensure_patient(db: Session, clinic_id: int, patient_id: int) -> None:
    patient = db.get(Patient, patient_id)
    if not patient or patient.clinic_id != clinic_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")


def validate_slot(db: Session, clinic_id: int, doctor_id: int, start: datetime,
                  end: datetime, exclude_id: int | None = None,
                  ignore_offer_id: int | None = None) -> None:
    ensure_doctor(db, clinic_id, doctor_id)
    if start.tzinfo is not None:
        start = start.replace(tzinfo=None)
    if end.tzinfo is not None:
        end = end.replace(tzinfo=None)
    if start.minute % SLOT_INTERVAL_MINUTES != 0 or start.second or start.microsecond:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Appointment start time must align to a {SLOT_INTERVAL_MINUTES}-minute interval",
        )
    if start.time() < CLINIC_OPEN_TIME or end.date() != start.date() or end.time() > CLINIC_CLOSE_TIME:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Appointments must fall within clinic hours (08:00-18:00)",
        )
    for break_start, break_end in configured_clinic_breaks():
        if start.time() < break_end and end.time() > break_start:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Appointments cannot overlap a configured clinic break",
            )
    if start < datetime.now():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Appointment cannot be in the past")

    query = select(Appointment).where(
        and_(
            Appointment.clinic_id == clinic_id,
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_(OCCUPYING_STATUSES),
            Appointment.scheduled_start < end,
            Appointment.scheduled_end > start,
        )
    )
    if exclude_id:
        query = query.where(Appointment.id != exclude_id)
    if db.scalar(query):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This time slot conflicts with an existing appointment")
    offer_query = select(WaitlistOffer).where(
        WaitlistOffer.clinic_id == clinic_id,
        WaitlistOffer.doctor_id == doctor_id,
        WaitlistOffer.status == "offer_sent",
        WaitlistOffer.expires_at > datetime.utcnow(),
        WaitlistOffer.slot_start < end,
        WaitlistOffer.slot_end > start,
    )
    if ignore_offer_id:
        offer_query = offer_query.where(WaitlistOffer.id != ignore_offer_id)
    if db.scalar(offer_query):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This slot is temporarily reserved for a waitlist offer")
