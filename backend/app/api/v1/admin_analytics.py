from datetime import datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.permissions import require_role
from app.database.connection import get_db
from app.models.commerce import Payment
from app.models.consultation import Consultation
from app.models.profiles import DoctorProfile, PatientProfile
from app.models.scheduling import Appointment
from app.models.user import User
from app.schemas.commerce import AdminAnalytics


router = APIRouter(prefix="/admin", tags=["Admin analytics"])
CANCELLED_STATUSES = {"cancelled", "canceled"}


@router.get("/analytics", response_model=AdminAnalytics)
def admin_analytics(
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    now = datetime.now()
    today = now.date()
    current_week = today - timedelta(days=today.weekday())
    first_week = current_week - timedelta(weeks=7)
    buckets = {
        first_week + timedelta(weeks=offset): 0
        for offset in range(8)
    }

    visits = db.scalars(
        select(Consultation).where(
            Consultation.ended_at.is_not(None),
            Consultation.started_at >= datetime.combine(first_week, time.min),
            Consultation.started_at <= now,
        )
    ).all()
    for visit in visits:
        week_start = visit.started_at.date() - timedelta(days=visit.started_at.weekday())
        if week_start in buckets:
            buckets[week_start] += 1

    revenue = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0))
    ) or Decimal("0")
    doctor_rows = db.execute(
        select(DoctorProfile.id, User.full_name)
        .join(User, User.id == DoctorProfile.user_id)
        .where(DoctorProfile.is_active.is_(True))
        .order_by(User.full_name, DoctorProfile.id)
    ).all()
    appointment_counts = dict(db.execute(
        select(Appointment.doctor_id, func.count(Appointment.id))
        .where(
            Appointment.appointment_date >= today,
            Appointment.appointment_date < today + timedelta(days=7),
            Appointment.cancelled_at.is_(None),
            func.lower(Appointment.status).notin_(CANCELLED_STATUSES),
        )
        .group_by(Appointment.doctor_id)
    ).all())
    new_patients = db.scalar(
        select(func.count(PatientProfile.id)).where(
            PatientProfile.created_at >= now - timedelta(days=7),
            PatientProfile.created_at <= now,
        )
    ) or 0

    return {
        "visits_per_week": [
            {"week_start": week_start, "count": buckets[week_start]}
            for week_start in sorted(buckets)
        ],
        "revenue": revenue,
        "doctor_load": [
            {
                "doctor_id": doctor_id,
                "doctor_name": doctor_name,
                "appointments": appointment_counts.get(doctor_id, 0),
            }
            for doctor_id, doctor_name in doctor_rows
        ],
        "new_patients": new_patients,
    }
