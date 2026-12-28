from datetime import date, datetime, time, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.clinic import User
from app.models.clinic_management import (
    Appointment,
    Patient,
    WaitlistOffer,
)
from app.services.appointment_service import BOOKING_STATUSES, OCCUPYING_STATUSES


def count_available_slots(db: Session, clinic_id: int, report_date: date) -> int:
    doctors = db.scalars(
        select(User).where(
            User.clinic_id == clinic_id,
            User.role == "doctor",
            User.is_active == True,
        )
    ).all()
    start_day = datetime.combine(report_date, time(8, 0))
    end_day = datetime.combine(report_date, time(18, 0))
    total = 0
    for doctor in doctors:
        appointments = db.scalars(
            select(Appointment).where(
                Appointment.clinic_id == clinic_id,
                Appointment.doctor_id == doctor.id,
                Appointment.status.in_(OCCUPYING_STATUSES),
                Appointment.scheduled_start >= start_day,
                Appointment.scheduled_start < end_day,
            )
        ).all()
        cursor = start_day
        while cursor + timedelta(minutes=30) <= end_day:
            slot_used = any(
                cursor < item.scheduled_start + timedelta(minutes=item.duration_minutes)
                and cursor + timedelta(minutes=30) > item.scheduled_start
                for item in appointments
            )
            if not slot_used:
                total += 1
            cursor += timedelta(minutes=30)
    return total


def build_daily_report(db: Session, clinic_id: int, report_date: date) -> dict:
    start = datetime.combine(report_date, time.min)
    end = start + timedelta(days=1)

    appointments = db.scalars(
        select(Appointment).where(
            Appointment.clinic_id == clinic_id,
            Appointment.scheduled_start >= start,
            Appointment.scheduled_start < end,
        )
    ).all()

    offers = db.scalars(
        select(WaitlistOffer).where(
            WaitlistOffer.clinic_id == clinic_id,
            WaitlistOffer.offered_at >= start,
            WaitlistOffer.offered_at < end,
        )
    ).all()

    registrations = db.scalars(
        select(Patient).where(
            Patient.clinic_id == clinic_id,
            Patient.created_at >= start,
            Patient.created_at < end,
        )
    ).all()

    return {
        "date": report_date.isoformat(),
        "total_appointments": len(appointments),
        "completed_appointments": len([item for item in appointments if item.status == "completed"]),
        "cancelled_appointments": len([item for item in appointments if item.status == "cancelled"]),
        "missed_appointments": len([item for item in appointments if item.status == "no_show"]),
        "upcoming_appointments": len([
            item for item in appointments
            if item.status in BOOKING_STATUSES and item.scheduled_start >= datetime.now()
        ]),
        "waitlist_offers_sent": len(offers),
        "successful_waitlist_conversions": len([item for item in offers if item.status == "accepted"]),
        "available_slots": count_available_slots(db, clinic_id, report_date),
        "new_patient_registrations": len(registrations),
    }
