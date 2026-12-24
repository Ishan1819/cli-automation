import logging
import smtplib
from datetime import date, datetime, time, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, select
from sqlalchemy.orm import Session
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.integrations.email_service import send_email
from app.models.clinic import Clinic, User
from app.models.clinic_management import Appointment, Patient, Reminder
from app.schemas.clinic_management import AppointmentCreate, AppointmentReschedule
from app.services.appointment_service import (
    CLINIC_CLOSE_TIME,
    CLINIC_OPEN_TIME,
    DEFAULT_APPOINTMENT_DURATION_MINUTES,
    SLOT_INTERVAL_MINUTES,
    ensure_doctor,
    ensure_patient,
    validate_slot,
)


router = APIRouter(prefix="/appointments", tags=["Appointments"])
logger = logging.getLogger(__name__)


def serialize(appointment: Appointment, db: Session) -> dict:
    patient = db.get(Patient, appointment.patient_id)
    patient_user = db.get(User, patient.user_id) if patient else None
    doctor = db.get(User, appointment.doctor_id)
    return {
        "id": appointment.id,
        "patient_id": appointment.patient_id,
        "patient_name": patient_user.full_name if patient_user else None,
        "doctor_id": appointment.doctor_id,
        "doctor_name": doctor.full_name if doctor else None,
        "scheduled_start": appointment.scheduled_start,
        "scheduled_end": appointment.scheduled_end,
        "duration_minutes": appointment.duration_minutes,
        "status": appointment.status,
        "reason": appointment.reason,
    }


def patient_profile(db: Session, user: User) -> Patient:
    patient = db.scalar(select(Patient).where(Patient.clinic_id == user.clinic_id, Patient.user_id == user.id))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return patient


@router.get("/availability")
def appointment_availability(
    doctor_id: int,
    appointment_date: date = Query(..., alias="date"),
    user: User = Depends(require_roles("doctor", "patient")),
    db: Session = Depends(get_db),
):
    ensure_doctor(db, user.clinic_id, doctor_id)
    day_start = datetime.combine(appointment_date, CLINIC_OPEN_TIME)
    day_end = datetime.combine(appointment_date, CLINIC_CLOSE_TIME)
    appointments = db.scalars(
        select(Appointment).where(
            and_(
                Appointment.clinic_id == user.clinic_id,
                Appointment.doctor_id == doctor_id,
                Appointment.status.in_(["scheduled", "completed"]),
                Appointment.scheduled_start < day_end,
                Appointment.scheduled_end > day_start,
            )
        )
    ).all()
    now = datetime.now()
    duration = DEFAULT_APPOINTMENT_DURATION_MINUTES
    last_start_offset = int((day_end - day_start).total_seconds() // 60) - duration
    slots = []
    for offset in range(0, last_start_offset + 1, SLOT_INTERVAL_MINUTES):
        slot_start = day_start + timedelta(minutes=offset)
        slot_end = slot_start + timedelta(minutes=duration)
        occupied = any(
            appointment.scheduled_start < slot_end
            and appointment.scheduled_end > slot_start
            for appointment in appointments
        )
        slots.append({
            "start": slot_start.isoformat(),
            "available": slot_start >= now and not occupied,
        })
    return {
        "doctor_id": doctor_id,
        "date": appointment_date.isoformat(),
        "interval_minutes": SLOT_INTERVAL_MINUTES,
        "duration_minutes": duration,
        "slots": slots,
    }


@router.get("/queue")
def patient_queue(user: User = Depends(require_roles("patient")), db: Session = Depends(get_db)):
    patient = patient_profile(db, user)
    now = datetime.now()
    day_start = datetime.combine(now.date(), time.min)
    day_end = day_start + timedelta(days=1)
    day_appointments = db.scalars(
        select(Appointment).where(
            and_(
                Appointment.clinic_id == user.clinic_id,
                Appointment.scheduled_start >= day_start,
                Appointment.scheduled_start < day_end,
                Appointment.status.in_(["scheduled", "completed"]),
            )
        ).order_by(Appointment.doctor_id, Appointment.scheduled_start, Appointment.id)
    ).all()
    patient_appointments = [
        item for item in day_appointments
        if item.patient_id == patient.id and item.status == "scheduled"
    ]
    entries = []
    for appointment in patient_appointments:
        doctor_appointments = [
            item for item in day_appointments if item.doctor_id == appointment.doctor_id
        ]
        token_number = next(
            index for index, item in enumerate(doctor_appointments, start=1)
            if item.id == appointment.id
        )
        ahead = [
            item for item in doctor_appointments
            if item.status == "scheduled"
            and item.scheduled_start < appointment.scheduled_start
            and item.scheduled_end > now
        ]
        cursor = now
        for earlier in ahead:
            cursor = max(cursor, earlier.scheduled_start, earlier.scheduled_end)
        cursor = max(cursor, appointment.scheduled_start)
        doctor = db.get(User, appointment.doctor_id)
        if now < appointment.scheduled_start:
            queue_status = "upcoming"
        elif now <= appointment.scheduled_end:
            queue_status = "in_progress"
        else:
            queue_status = "awaiting_clinic_update"
        entries.append({
            "appointment_id": appointment.id,
            "doctor_name": doctor.full_name if doctor else "Clinic doctor",
            "scheduled_start": appointment.scheduled_start.isoformat(),
            "token_number": token_number,
            "position": len(ahead) + 1,
            "patients_ahead": len(ahead),
            "estimated_wait_minutes": max(0, int((cursor - now).total_seconds() // 60)),
            "status": queue_status,
        })
    return {"checked_at": now.isoformat(), "entries": entries}


@router.get("/")
def list_appointments(
    scope: str = Query(default="all"),
    user: User = Depends(require_roles("doctor", "patient")),
    db: Session = Depends(get_db),
):
    query = select(Appointment).where(Appointment.clinic_id == user.clinic_id)
    if user.role == "patient":
        patient = patient_profile(db, user)
        query = query.where(Appointment.patient_id == patient.id)
    elif scope == "today":
        today = datetime.now().date()
        query = query.where(
            Appointment.scheduled_start >= datetime.combine(today, datetime.min.time()),
            Appointment.scheduled_start < datetime.combine(today, datetime.max.time()),
        )
    appointments = db.scalars(query.order_by(Appointment.scheduled_start.desc())).all()
    return [serialize(item, db) for item in appointments]


@router.post("/", status_code=201)
def create_appointment(payload: AppointmentCreate,
                       user: User = Depends(require_roles("doctor", "patient")),
                       db: Session = Depends(get_db)):
    if user.role == "patient":
        patient = patient_profile(db, user)
        payload_patient_id = patient.id
    else:
        payload_patient_id = payload.patient_id

    ensure_patient(db, user.clinic_id, payload_patient_id)
    ensure_doctor(db, user.clinic_id, payload.doctor_id)
    start = payload.scheduled_start.replace(tzinfo=None)
    end = start + timedelta(minutes=payload.duration_minutes)
    validate_slot(db, user.clinic_id, payload.doctor_id, start, end)
    appointment = Appointment(
        clinic_id=user.clinic_id,
        patient_id=payload_patient_id,
        doctor_id=payload.doctor_id,
        scheduled_start=start,
        scheduled_end=end,
        duration_minutes=payload.duration_minutes,
        status="scheduled",
        reason=payload.reason,
    )
    db.add(appointment)
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="This time slot was just reserved")
    db.refresh(appointment)
    from app.services.reminder_service import schedule_appointment_reminders
    confirmation_reminder = schedule_appointment_reminders(db, appointment)
    db.commit()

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
        send_email(patient_user.email, subject, body)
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

    response = serialize(appointment, db)
    response["confirmation_email_status"] = email_status
    return response


@router.patch("/{appointment_id}/reschedule")
def reschedule_appointment(appointment_id: int, payload: AppointmentReschedule,
                           user: User = Depends(require_roles("doctor", "patient")),
                           db: Session = Depends(get_db)):
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if user.role == "patient":
        patient = patient_profile(db, user)
        if appointment.patient_id != patient.id:
            raise HTTPException(status_code=403, detail="Not authorized for this appointment")
    if appointment.status not in ("scheduled",):
        raise HTTPException(status_code=409, detail="Only scheduled appointments can be rescheduled")
    start = payload.scheduled_start.replace(tzinfo=None)
    end = start + timedelta(minutes=payload.duration_minutes)
    validate_slot(db, user.clinic_id, appointment.doctor_id, start, end, appointment.id)
    appointment.scheduled_start = start
    appointment.scheduled_end = end
    appointment.duration_minutes = payload.duration_minutes
    db.commit()
    reminders = db.scalars(
        select(Reminder).where(
            Reminder.appointment_id == appointment.id,
            Reminder.status.in_(["scheduled", "retrying"]),
        )
    ).all()
    for reminder in reminders:
        if reminder.reminder_type == "appointment_upcoming":
            reminder.scheduled_for = appointment.scheduled_start - timedelta(hours=24)
    db.commit()
    db.refresh(appointment)
    return serialize(appointment, db)


@router.post("/{appointment_id}/cancel")
def cancel_appointment(appointment_id: int,
                       user: User = Depends(require_roles("doctor", "patient")),
                       db: Session = Depends(get_db)):
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if user.role == "patient":
        patient = patient_profile(db, user)
        if appointment.patient_id != patient.id:
            raise HTTPException(status_code=403, detail="Not authorized for this appointment")
    if appointment.status not in ("scheduled",):
        raise HTTPException(status_code=409, detail="Appointment cannot be cancelled")
    appointment.status = "cancelled"
    db.commit()
    reminders = db.scalars(
        select(Reminder).where(
            Reminder.appointment_id == appointment.id,
            Reminder.status.in_(["scheduled", "retrying", "queued"]),
        )
    ).all()
    for reminder in reminders:
        reminder.status = "cancelled"
    db.commit()
    db.refresh(appointment)
    from app.services.waitlist_service import offer_next
    offer_next(db, appointment.clinic_id, appointment.doctor_id,
               appointment.scheduled_start, appointment.scheduled_end)
    return serialize(appointment, db)


@router.post("/{appointment_id}/status")
def update_status(appointment_id: int, status_value: str = Query(..., alias="status"),
                  user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.clinic_id != user.clinic_id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if status_value not in ("completed", "no_show", "scheduled"):
        raise HTTPException(status_code=400, detail="Invalid appointment status")
    appointment.status = status_value
    db.commit()
    db.refresh(appointment)
    return serialize(appointment, db)
