from datetime import date, datetime

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.profiles import DoctorProfile, PatientProfile
from app.models.scheduling import Appointment
from app.models.user import User
from app.schemas.appointments import AppointmentCreate
from app.services.appointment_slots import available_slot_times, lock_doctor_schedule
from app.services.appointment_notifications import schedule_appointment_notifications
from app.services.notifications import create_notification


def create_patient_appointment(
    db: Session,
    user: User,
    patient: PatientProfile,
    payload: AppointmentCreate,
    confirmation_already_delivered: bool = False,
) -> Appointment:
    if payload.appointment_date < date.today():
        raise HTTPException(status_code=400, detail="Appointment date must not be in the past")
    if (
        payload.appointment_date == date.today()
        and payload.start_time <= datetime.now().replace(tzinfo=None).time()
    ):
        raise HTTPException(status_code=400, detail="Appointment time must be in the future")

    lock_doctor_schedule(db, payload.doctor_id)
    if payload.start_time not in available_slot_times(
        db, payload.doctor_id, payload.appointment_date
    ):
        db.rollback()
        raise HTTPException(status_code=409, detail="Appointment slot is not available")

    appointment = Appointment(
        patient_id=patient.id,
        doctor_id=payload.doctor_id,
        appointment_date=payload.appointment_date,
        start_time=payload.start_time,
        status="confirmed",
        reason=payload.reason,
        created_at=datetime.now(),
    )
    db.add(appointment)
    db.flush()
    schedule_appointment_notifications(
        db,
        appointment,
        include_confirmation=not confirmation_already_delivered,
    )
    doctor = db.get(DoctorProfile, payload.doctor_id)
    if not doctor:
        db.rollback()
        raise HTTPException(status_code=404, detail="Doctor not found")

    appointment_summary = (
        f"Appointment booked for {payload.appointment_date.isoformat()} "
        f"at {payload.start_time.strftime('%H:%M')}."
    )
    create_notification(
        db,
        user.id,
        "appointment",
        "Appointment booked",
        appointment_summary,
    )
    create_notification(
        db,
        doctor.user_id,
        "appointment",
        "New appointment",
        appointment_summary,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Appointment slot is already booked",
        ) from exc
    db.refresh(appointment)
    return appointment
