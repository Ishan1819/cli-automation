from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import require_role
from app.database.connection import get_db
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.scheduling import Appointment, WaitlistEntry
from app.models.user import User
from app.schemas.appointments import WaitlistJoin, WaitlistResponse
from app.services.appointment_slots import CANCELLED_STATUSES, lock_doctor_schedule


router = APIRouter(prefix="/waitlist", tags=["Waiting list"])


def _patient_profile(db: Session, user: User) -> PatientProfile:
    patient = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not patient:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    return patient


def _entry_response(
    entry: WaitlistEntry,
    queue_position: int | None,
) -> dict:
    return {
        "id": entry.id,
        "patient_id": entry.patient_id,
        "doctor_id": entry.doctor_id,
        "preferred_date": entry.preferred_date,
        "status": entry.status,
        "queue_position": queue_position,
        "notified_at": entry.notified_at,
        "created_at": entry.created_at,
    }


@router.post("", response_model=WaitlistResponse, status_code=status.HTTP_201_CREATED)
def join_waiting_list(
    payload: WaitlistJoin,
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    if payload.preferred_date < date.today():
        raise HTTPException(status_code=400, detail="Waiting-list date must not be in the past")

    patient = _patient_profile(db, user)
    lock_doctor_schedule(db, payload.doctor_id)
    doctor = db.get(DoctorProfile, payload.doctor_id)
    if not doctor or not doctor.is_active:
        raise HTTPException(status_code=404, detail="Doctor not found")

    booking = db.scalar(
        select(Appointment.id).where(
            Appointment.patient_id == patient.id,
            Appointment.doctor_id == payload.doctor_id,
            Appointment.appointment_date == payload.preferred_date,
            Appointment.cancelled_at.is_(None),
            func.lower(Appointment.status).notin_(CANCELLED_STATUSES),
        )
    )
    if booking:
        raise HTTPException(
            status_code=409,
            detail="You already have an appointment with this doctor on that date",
        )

    existing = db.scalar(
        select(WaitlistEntry.id).where(
            WaitlistEntry.patient_id == patient.id,
            WaitlistEntry.doctor_id == payload.doctor_id,
            WaitlistEntry.preferred_date == payload.preferred_date,
            WaitlistEntry.status.in_(("waiting", "notified")),
        )
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail="You are already on this doctor's waiting list for that date",
        )

    entry = WaitlistEntry(
        patient_id=patient.id,
        doctor_id=payload.doctor_id,
        preferred_date=payload.preferred_date,
        status="waiting",
        created_at=datetime.now(),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)

    queued_entries = db.scalars(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.doctor_id == entry.doctor_id,
            WaitlistEntry.preferred_date == entry.preferred_date,
            WaitlistEntry.status == "waiting",
        )
        .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
    ).all()
    position = next(
        index for index, queued in enumerate(queued_entries, start=1)
        if queued.id == entry.id
    )
    return _entry_response(entry, position)


@router.get("", response_model=list[WaitlistResponse])
def my_waiting_list(
    user: User = Depends(require_role("patient")),
    db: Session = Depends(get_db),
):
    patient = _patient_profile(db, user)
    entries = db.scalars(
        select(WaitlistEntry)
        .where(WaitlistEntry.patient_id == patient.id)
        .order_by(WaitlistEntry.preferred_date, WaitlistEntry.created_at, WaitlistEntry.id)
    ).all()

    queue_positions = {}
    for entry in entries:
        if entry.status != "waiting":
            continue
        key = (entry.doctor_id, entry.preferred_date)
        if key not in queue_positions:
            ordered = db.scalars(
                select(WaitlistEntry)
                .where(
                    WaitlistEntry.doctor_id == entry.doctor_id,
                    WaitlistEntry.preferred_date == entry.preferred_date,
                    WaitlistEntry.status == "waiting",
                )
                .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
            ).all()
            queue_positions[key] = {
                queued.id: index for index, queued in enumerate(ordered, start=1)
            }
    return [
        _entry_response(
            entry,
            queue_positions.get((entry.doctor_id, entry.preferred_date), {}).get(entry.id),
        )
        for entry in entries
    ]
