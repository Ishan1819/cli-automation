from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.profiles import DoctorProfile
from app.models.scheduling import Appointment, DoctorLeave, DoctorSchedule


CANCELLED_STATUSES = {"cancelled", "canceled"}


def scheduled_slot_times(db: Session, doctor_id: int, appointment_date: date) -> set[time]:
    doctor = db.get(DoctorProfile, doctor_id)
    if not doctor or not doctor.is_active:
        raise HTTPException(status_code=404, detail="Doctor not found")

    on_leave = db.scalar(
        select(DoctorLeave.id).where(
            DoctorLeave.doctor_id == doctor_id,
            DoctorLeave.leave_date == appointment_date,
        )
    )
    if on_leave is not None:
        return set()

    if doctor.opening_hours and doctor.opening_hours.strip():
        try:
            opening_text, closing_text = doctor.opening_hours.split("-", maxsplit=1)
            opening_time = datetime.strptime(opening_text.strip(), "%I:%M %p").time()
            closing_time = datetime.strptime(closing_text.strip(), "%I:%M %p").time()
        except ValueError as exc:
            raise HTTPException(
                status_code=500,
                detail="Doctor opening hours must use the format '9:00 AM - 6:00 PM'",
            ) from exc
        if closing_time <= opening_time:
            raise HTTPException(status_code=500, detail="Doctor opening hours are invalid")

        slots = set()
        current = datetime.combine(appointment_date, opening_time)
        end = datetime.combine(appointment_date, closing_time)
        step = timedelta(minutes=15)
        while current + step <= end:
            slots.add(current.time())
            current += step
        return slots

    schedules = db.scalars(
        select(DoctorSchedule).where(
            DoctorSchedule.doctor_id == doctor_id,
            DoctorSchedule.weekday == appointment_date.weekday(),
            DoctorSchedule.is_active.is_(True),
        )
    ).all()
    slots: set[time] = set()
    for schedule in schedules:
        if schedule.slot_minutes <= 0 or schedule.end_time <= schedule.start_time:
            raise HTTPException(status_code=500, detail="Doctor schedule is invalid")
        current = datetime.combine(appointment_date, schedule.start_time)
        end = datetime.combine(appointment_date, schedule.end_time)
        step = timedelta(minutes=schedule.slot_minutes)
        while current + step <= end:
            slots.add(current.time())
            current += step
    return slots


def available_slot_times(
    db: Session,
    doctor_id: int,
    appointment_date: date,
) -> set[time]:
    scheduled = scheduled_slot_times(db, doctor_id, appointment_date)
    if not scheduled:
        return set()

    booked = set(
        db.scalars(
            select(Appointment.start_time).where(
                Appointment.doctor_id == doctor_id,
                Appointment.appointment_date == appointment_date,
                Appointment.cancelled_at.is_(None),
                func.lower(Appointment.status).notin_(CANCELLED_STATUSES),
            )
        ).all()
    )
    return scheduled - booked


def lock_doctor_schedule(db: Session, doctor_id: int) -> None:
    db.scalar(
        select(DoctorProfile.id)
        .where(DoctorProfile.id == doctor_id)
        .with_for_update()
    )
