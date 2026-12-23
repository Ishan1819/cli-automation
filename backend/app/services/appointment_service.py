from datetime import datetime, time
from fastapi import HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.orm import Session
from app.models.clinic import User
from app.models.clinic_management import Appointment, Patient


SLOT_INTERVAL_MINUTES = 15
DEFAULT_APPOINTMENT_DURATION_MINUTES = 30
CLINIC_OPEN_TIME = time(8, 0)
CLINIC_CLOSE_TIME = time(18, 0)


def ensure_doctor(db: Session, clinic_id: int, doctor_id: int) -> None:
    doctor = db.get(User, doctor_id)
    if not doctor or doctor.clinic_id != clinic_id or doctor.role != "doctor":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor not found")


def ensure_patient(db: Session, clinic_id: int, patient_id: int) -> None:
    patient = db.get(Patient, patient_id)
    if not patient or patient.clinic_id != clinic_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")


def validate_slot(db: Session, clinic_id: int, doctor_id: int, start: datetime,
                  end: datetime, exclude_id: int | None = None) -> None:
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
    if start < datetime.now():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Appointment cannot be in the past")

    query = select(Appointment).where(
        and_(
            Appointment.clinic_id == clinic_id,
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_(["scheduled", "completed"]),
            Appointment.scheduled_start < end,
            Appointment.scheduled_end > start,
        )
    )
    if exclude_id:
        query = query.where(Appointment.id != exclude_id)
    if db.scalar(query):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This time slot conflicts with an existing appointment")
