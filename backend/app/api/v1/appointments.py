from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import get_current_user, require_role
from app.database.connection import get_db
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.consultation import Consultation
from app.models.scheduling import Appointment
from app.models.user import User
from app.schemas.appointments import (
    AppointmentCreate,
    AppointmentReschedule,
    AppointmentResponse,
    DoctorQueueEntry,
    PatientQueueEntry,
)
from app.services.appointment_slots import (
    available_slot_times,
    lock_doctor_schedule,
)
from app.services.appointment_notifications import cancel_pending_appointment_notifications
from app.services.appointment_booking import create_patient_appointment
from app.services.appointment_notifications import reschedule_appointment_notifications
from app.services.notifications import create_notification
from app.services.waiting_list import notify_next_waiting_patient


router = APIRouter(tags=["Appointments and queue"])
CANCELLED_STATUSES = {"cancelled", "canceled"}


def _now() -> datetime:
    return datetime.now()


def _patient_profile(db: Session, user: User) -> PatientProfile:
    patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return patient


def _doctor_profile(db: Session, user: User) -> DoctorProfile:
    doctor = db.scalar(select(DoctorProfile).where(DoctorProfile.user_id == user.id))
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor profile not found")
    return doctor


@router.post(
    "/appointments",
    response_model=AppointmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def book_appointment(
    payload: AppointmentCreate,
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = _patient_profile(db, user)
    return create_patient_appointment(db, user, patient, payload)


@router.get("/appointments", response_model=list[AppointmentResponse])
def list_appointments(
    scope: str = Query(default="all", pattern="^(all|today|upcoming)$"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role not in {"admin", "doctor", "patient"}:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    filters = []
    if user.role == "patient":
        filters.append(Appointment.patient_id == _patient_profile(db, user).id)
    elif user.role == "doctor":
        doctor = _doctor_profile(db, user)
        filters.append(Appointment.doctor_id == doctor.id)

    today = date.today()
    if scope == "today":
        filters.append(Appointment.appointment_date == today)
    elif scope == "upcoming":
        filters.append(Appointment.appointment_date >= today)
    if user.role == "doctor":
        prior_visits = (
            select(Consultation.id)
            .where(
                Consultation.patient_id == Appointment.patient_id,
                Consultation.ended_at.is_not(None),
                Consultation.appointment_id != Appointment.id,
            )
            .exists()
        )
        rows = db.execute(
            select(Appointment, User.full_name, prior_visits)
            .join(PatientProfile, PatientProfile.id == Appointment.patient_id)
            .join(User, User.id == PatientProfile.user_id)
            .where(*filters)
            .order_by(Appointment.appointment_date, Appointment.start_time, Appointment.id)
        ).all()
        return [
            {
                "id": appointment.id,
                "patient_id": appointment.patient_id,
                "doctor_id": appointment.doctor_id,
                "appointment_date": appointment.appointment_date,
                "start_time": appointment.start_time,
                "status": appointment.status,
                "token_no": appointment.token_no,
                "reason": appointment.reason,
                "checked_in_at": appointment.checked_in_at,
                "cancelled_at": appointment.cancelled_at,
                "created_at": appointment.created_at,
                "patient_name": patient_name,
                "is_new_patient": not has_previous_visits,
            }
            for appointment, patient_name, has_previous_visits in rows
        ]
    return db.scalars(
        select(Appointment)
        .where(*filters)
        .order_by(Appointment.appointment_date, Appointment.start_time, Appointment.id)
    ).all()


@router.delete("/appointments/{appointment_id}", response_model=AppointmentResponse)
def cancel_appointment(
    appointment_id: int,
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = _patient_profile(db, user)
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.patient_id != patient.id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if appointment.cancelled_at is not None or appointment.status.lower() in CANCELLED_STATUSES:
        raise HTTPException(status_code=409, detail="Appointment is already cancelled")
    if appointment.status in {"in_consultation", "completed"}:
        raise HTTPException(status_code=409, detail="Consultation has already started")

    lock_doctor_schedule(db, appointment.doctor_id)
    db.refresh(appointment)
    if appointment.cancelled_at is not None or appointment.status.lower() in CANCELLED_STATUSES:
        raise HTTPException(status_code=409, detail="Appointment is already cancelled")
    if appointment.status in {"in_consultation", "completed"}:
        raise HTTPException(status_code=409, detail="Consultation has already started")

    now = _now()
    appointment.status = "cancelled"
    appointment.cancelled_at = now
    cancel_pending_appointment_notifications(db, appointment.id)
    db.flush()
    notify_next_waiting_patient(
        db,
        appointment.doctor_id,
        appointment.appointment_date,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Unable to release this appointment slot") from exc
    db.refresh(appointment)
    return appointment


@router.post(
    "/appointments/{appointment_id}/reschedule",
    response_model=AppointmentResponse,
)
def reschedule_appointment(
    appointment_id: int,
    payload: AppointmentReschedule,
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = _patient_profile(db, user)
    appointment = db.get(Appointment, appointment_id)
    if not appointment or appointment.patient_id != patient.id:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if appointment.status.lower() in CANCELLED_STATUSES or appointment.status in {
        "completed",
        "in_consultation",
        "checked_in",
        "no_show",
    }:
        raise HTTPException(status_code=409, detail="This appointment cannot be rescheduled")

    lock_doctor_schedule(db, appointment.doctor_id)
    db.refresh(appointment)
    now = _now()
    current_start = datetime.combine(appointment.appointment_date, appointment.start_time)
    if current_start <= now + timedelta(hours=1):
        raise HTTPException(
            status_code=409,
            detail="Rescheduling is allowed only more than 1 hour before the appointment",
        )

    new_start = datetime.combine(payload.appointment_date, payload.start_time)
    if new_start <= now:
        raise HTTPException(status_code=422, detail="The new date and time must be in the future")

    same_slot = (
        payload.appointment_date == appointment.appointment_date
        and payload.start_time == appointment.start_time
    )
    if not same_slot and payload.start_time not in available_slot_times(
        db, appointment.doctor_id, payload.appointment_date
    ):
        db.rollback()
        raise HTTPException(status_code=409, detail="That slot is no longer available. Please choose another time.")

    appointment.appointment_date = payload.appointment_date
    appointment.start_time = payload.start_time
    reschedule_appointment_notifications(db, appointment)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Unable to reschedule this appointment") from exc
    db.refresh(appointment)
    return appointment


@router.post(
    "/admin/appointments/{appointment_id}/check-in",
    response_model=AppointmentResponse,
)
def check_in_appointment(
    appointment_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    appointment = db.get(Appointment, appointment_id)
    if not appointment:
        raise HTTPException(status_code=404, detail="Appointment not found")

    lock_doctor_schedule(db, appointment.doctor_id)
    db.refresh(appointment)
    if appointment.cancelled_at is not None or appointment.status.lower() in CANCELLED_STATUSES:
        raise HTTPException(status_code=409, detail="Cancelled appointments cannot be checked in")
    if appointment.checked_in_at is not None and appointment.token_no is not None:
        return appointment

    last_token = db.scalar(
        select(func.max(Appointment.token_no)).where(
            Appointment.doctor_id == appointment.doctor_id,
            Appointment.appointment_date == appointment.appointment_date,
            Appointment.token_no.is_not(None),
        )
    )
    appointment.token_no = (last_token or 0) + 1
    appointment.checked_in_at = _now()
    appointment.status = "checked_in"
    db.commit()
    db.refresh(appointment)
    return appointment


@router.get(
    "/doctors/{doctor_id}/queue",
    response_model=list[DoctorQueueEntry],
)
def doctor_queue(
    doctor_id: int,
    appointment_date: date = Query(alias="date"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doctor = db.get(DoctorProfile, doctor_id)
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")
    if user.role == "doctor":
        if doctor.user_id != user.id:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
    elif user.role != "admin":
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    rows = db.execute(
        select(Appointment, PatientProfile, User)
        .join(PatientProfile, PatientProfile.id == Appointment.patient_id)
        .join(User, User.id == PatientProfile.user_id)
        .where(
            Appointment.doctor_id == doctor_id,
            Appointment.appointment_date == appointment_date,
            Appointment.status == "checked_in",
            Appointment.token_no.is_not(None),
        )
        .order_by(Appointment.token_no, Appointment.checked_in_at, Appointment.id)
    ).all()
    return [
        {
            "appointment_id": appointment.id,
            "patient_id": appointment.patient_id,
            "patient_name": patient_user.full_name,
            "appointment_date": appointment.appointment_date,
            "start_time": appointment.start_time,
            "token_no": appointment.token_no,
            "checked_in_at": appointment.checked_in_at,
            "status": appointment.status,
        }
        for appointment, _patient, patient_user in rows
    ]


@router.get("/appointments/queue", response_model=list[PatientQueueEntry])
def patient_queue(
    appointment_date: date | None = Query(default=None, alias="date"),
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = _patient_profile(db, user)
    appointment_date = appointment_date or date.today()
    appointments = db.scalars(
        select(Appointment)
        .where(
            Appointment.patient_id == patient.id,
            Appointment.appointment_date == appointment_date,
            Appointment.status == "checked_in",
            Appointment.token_no.is_not(None),
        )
        .order_by(Appointment.doctor_id, Appointment.token_no)
    ).all()

    entries = []
    for appointment in appointments:
        doctor_queue = db.scalars(
            select(Appointment)
            .where(
                Appointment.doctor_id == appointment.doctor_id,
                Appointment.appointment_date == appointment_date,
                Appointment.status == "checked_in",
                Appointment.token_no.is_not(None),
            )
            .order_by(Appointment.token_no, Appointment.checked_in_at, Appointment.id)
        ).all()
        position = next(
            index
            for index, queued in enumerate(doctor_queue, start=1)
            if queued.id == appointment.id
        )
        doctor = db.get(DoctorProfile, appointment.doctor_id)
        doctor_user = db.get(User, doctor.user_id) if doctor else None
        entries.append({
            "appointment_id": appointment.id,
            "doctor_id": appointment.doctor_id,
            "doctor_name": doctor_user.full_name if doctor_user else "Doctor",
            "appointment_date": appointment.appointment_date,
            "start_time": appointment.start_time,
            "token_no": appointment.token_no,
            "queue_position": position,
            "patients_ahead": position - 1,
            "status": appointment.status,
        })
    return entries
