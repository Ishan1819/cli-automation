from datetime import datetime, time, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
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
    days: int | None = Query(default=None, ge=1, le=90),
    _admin: User = Depends(require_role("admin")),
    db: Session = Depends(get_db),
):
    now = datetime.now()
    today = now.date()
    current_week = today - timedelta(days=today.weekday())
    period_start = today - timedelta(days=days - 1) if days else None
    first_week = (
        period_start - timedelta(days=period_start.weekday())
        if period_start
        else current_week - timedelta(weeks=7)
    )
    last_week = current_week
    buckets = {
        first_week + timedelta(weeks=offset): 0
        for offset in range((last_week - first_week).days // 7 + 1)
    }
    weekly_revenue = {week_start: Decimal("0") for week_start in buckets}
    weekly_patients = {week_start: 0 for week_start in buckets}
    period_floor = datetime.combine(period_start or first_week, time.min)

    visit_query = select(Consultation).where(
        Consultation.ended_at.is_not(None),
        Consultation.started_at >= period_floor,
        Consultation.started_at <= now,
    )
    visits = db.scalars(visit_query).all()
    for visit in visits:
        week_start = visit.started_at.date() - timedelta(days=visit.started_at.weekday())
        if week_start in buckets:
            buckets[week_start] += 1

    revenue_query = select(func.coalesce(func.sum(Payment.amount), 0))
    if period_start:
        revenue_query = revenue_query.where(
            Payment.paid_at >= datetime.combine(period_start, time.min),
            Payment.paid_at <= now,
        )
    revenue = db.scalar(revenue_query) or Decimal("0")
    payment_rows = db.execute(
        select(Payment.paid_at, Payment.amount).where(
            Payment.paid_at >= period_floor,
            Payment.paid_at <= now,
        )
    ).all()
    for paid_at, amount in payment_rows:
        week_start = paid_at.date() - timedelta(days=paid_at.weekday())
        if week_start in weekly_revenue:
            weekly_revenue[week_start] += amount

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
            Appointment.appointment_date < today + timedelta(days=days or 7),
            Appointment.cancelled_at.is_(None),
            func.lower(Appointment.status).notin_(CANCELLED_STATUSES),
        )
        .group_by(Appointment.doctor_id)
    ).all())
    patient_start = datetime.combine(period_start, time.min) if period_start else now - timedelta(days=7)
    new_patients = db.scalar(
        select(func.count(PatientProfile.id)).where(
            PatientProfile.created_at >= patient_start,
            PatientProfile.created_at <= now,
        )
    ) or 0
    patient_rows = db.scalars(
        select(PatientProfile.created_at).where(
            PatientProfile.created_at >= period_floor,
            PatientProfile.created_at <= now,
        )
    ).all()
    for created_at in patient_rows:
        week_start = created_at.date() - timedelta(days=created_at.weekday())
        if week_start in weekly_patients:
            weekly_patients[week_start] += 1

    appointment_status_rows = db.execute(
        select(Appointment.status, func.count(Appointment.id))
        .where(
            Appointment.created_at >= period_floor,
            Appointment.created_at <= now,
        )
        .group_by(Appointment.status)
        .order_by(Appointment.status)
    ).all()

    return {
        "visits_per_week": [
            {"week_start": week_start, "count": buckets[week_start]}
            for week_start in sorted(buckets)
        ],
        "revenue_per_week": [
            {"week_start": week_start, "amount": weekly_revenue[week_start]}
            for week_start in sorted(weekly_revenue)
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
        "new_patients_per_week": [
            {"week_start": week_start, "count": weekly_patients[week_start]}
            for week_start in sorted(weekly_patients)
        ],
        "appointments_by_status": [
            {"status": status, "count": count}
            for status, count in appointment_status_rows
        ],
    }
