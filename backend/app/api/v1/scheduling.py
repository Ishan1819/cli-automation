from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import require_role
from app.database.connection import get_db
from app.models.profiles import DoctorProfile
from app.models.scheduling import DoctorLeave, DoctorSchedule
from app.services.appointment_slots import available_slot_times
from app.models.user import User
from app.schemas.scheduling import (
    DoctorLeaveInput,
    DoctorLeaveResponse,
    DoctorScheduleResponse,
    DoctorSchedulesUpdate,
    DoctorSlotsResponse,
)
from app.schemas.profiles import DoctorDirectoryResponse


router = APIRouter(tags=["Doctor scheduling"])


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _require_doctor(db: Session, doctor_id: int) -> DoctorProfile:
    doctor = db.get(DoctorProfile, doctor_id)
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")
    return doctor


@router.get("/doctors", response_model=list[DoctorDirectoryResponse])
def list_active_doctors(db: Session = Depends(get_db)):
    rows = db.execute(
        select(DoctorProfile, User)
        .join(User, User.id == DoctorProfile.user_id)
        .where(DoctorProfile.is_active.is_(True), User.is_active.is_(True))
        .order_by(User.full_name, DoctorProfile.id)
    ).all()
    return [
        {
            "id": doctor.id,
            "user_id": user.id,
            "full_name": user.full_name,
            "specialty": doctor.specialty,
            "qualification": doctor.qualification,
            "consultation_fee": doctor.consultation_fee,
        }
        for doctor, user in rows
    ]


@router.get(
    "/admin/doctors/{doctor_id}/schedules",
    response_model=list[DoctorScheduleResponse],
)
def list_doctor_schedules(
    doctor_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    _require_doctor(db, doctor_id)
    return db.scalars(
        select(DoctorSchedule)
        .where(DoctorSchedule.doctor_id == doctor_id)
        .order_by(DoctorSchedule.weekday, DoctorSchedule.start_time)
    ).all()


@router.put(
    "/admin/doctors/{doctor_id}/schedules",
    response_model=list[DoctorScheduleResponse],
)
def replace_doctor_schedules(
    doctor_id: int,
    payload: DoctorSchedulesUpdate,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    _require_doctor(db, doctor_id)
    db.execute(delete(DoctorSchedule).where(DoctorSchedule.doctor_id == doctor_id))
    schedules = [
        DoctorSchedule(
            doctor_id=doctor_id,
            weekday=item.weekday,
            start_time=item.start_time,
            end_time=item.end_time,
            slot_minutes=item.slot_minutes,
            is_active=item.is_active,
            created_at=_now(),
        )
        for item in payload.schedules
    ]
    db.add_all(schedules)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Schedule entries must have unique start times per weekday") from exc
    return schedules


@router.get(
    "/admin/doctors/{doctor_id}/leaves",
    response_model=list[DoctorLeaveResponse],
)
def list_doctor_leaves(
    doctor_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    _require_doctor(db, doctor_id)
    return db.scalars(
        select(DoctorLeave)
        .where(DoctorLeave.doctor_id == doctor_id)
        .order_by(DoctorLeave.leave_date)
    ).all()


@router.post(
    "/admin/doctors/{doctor_id}/leaves",
    response_model=DoctorLeaveResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_doctor_leave(
    doctor_id: int,
    payload: DoctorLeaveInput,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    _require_doctor(db, doctor_id)
    leave = DoctorLeave(
        doctor_id=doctor_id,
        leave_date=payload.leave_date,
        reason=payload.reason,
        created_at=_now(),
    )
    db.add(leave)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A leave is already set for this date") from exc
    return leave


@router.delete(
    "/admin/doctors/{doctor_id}/leaves/{leave_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_doctor_leave(
    doctor_id: int,
    leave_id: int,
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    leave = db.scalar(
        select(DoctorLeave).where(
            DoctorLeave.id == leave_id,
            DoctorLeave.doctor_id == doctor_id,
        )
    )
    if not leave:
        raise HTTPException(status_code=404, detail="Doctor leave not found")
    db.delete(leave)
    db.commit()


@router.get("/doctors/{doctor_id}/slots", response_model=DoctorSlotsResponse)
def get_doctor_slots(
    doctor_id: int,
    date: date,
    db: Session = Depends(get_db),
):
    return {
        "doctor_id": doctor_id,
        "date": date,
        "slots": [
            slot.strftime("%H:%M")
            for slot in sorted(available_slot_times(db, doctor_id, date))
        ],
    }
