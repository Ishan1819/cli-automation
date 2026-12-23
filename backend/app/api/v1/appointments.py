from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, select
from sqlalchemy.orm import Session
from app.core.permissions import require_roles
from app.database.connection import get_db
from app.models.clinic import User
from app.models.clinic_management import Appointment, Patient, Reminder
from app.schemas.clinic_management import AppointmentCreate, AppointmentReschedule
from app.services.appointment_service import ensure_doctor, ensure_patient, validate_slot


router = APIRouter(prefix="/appointments", tags=["Appointments"])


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
        today = datetime.utcnow().date()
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
    schedule_appointment_reminders(db, appointment)
    db.commit()
    return serialize(appointment, db)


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
